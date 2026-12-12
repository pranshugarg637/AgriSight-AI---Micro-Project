"""
Attention ResNet U-Net for lesion segmentation (architecture variant "attn_resunet").

This is the improved design suggested for AgriSight's lesion add-on:

    leaf image
      -> ResNet encoder (feature extraction, going down)
           stem   : conv1+bn+relu   stride 2
           layer1 : after maxpool   stride 4
           layer2 :                 stride 8
           layer3 :                 stride 16
           layer4 :                 stride 32
      -> channel attention "CA" on layer4      (squeeze-and-excitation / CBAM channel branch)
      -> pyramid pooling bridge (ASPP)         (multi-scale context at the bottom of the U)
      -> 4 decoder blocks "D" going up; each one is fed a skip connection that first
         passes through an attention gate "A" (Oktay et al., 2018)
      -> 1x1 conv -> ONE logit channel (lesion vs not-lesion)

Output shape: (B, 1, H, W), the same contract as `LesionUNet` in model.py. Apply
sigmoid outside the model for per-pixel lesion probability.

Every block can be switched off with a constructor flag, so the ablation
(app.segmentation.run_ablation) can measure what each part adds:

    use_attention_gates   -> "A" circles on the skip connections
    use_channel_attention -> "CA" at the deepest level
    use_aspp              -> pyramid pooling bridge (off = plain conv bottleneck)

Nothing here has been trained yet: results only exist once
`python -m app.segmentation.train --arch attn_resunet` has been run.
"""
from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F
from torchvision import models

from app.segmentation.model import _ConvBlock

# encoder name -> (builder, ImageNet weights enum, channels of stem/layer1/layer2/layer3/layer4)
_ENCODERS = {
    "resnet18": (models.resnet18, models.ResNet18_Weights.IMAGENET1K_V1, (64, 64, 128, 256, 512)),
    "resnet34": (models.resnet34, models.ResNet34_Weights.IMAGENET1K_V1, (64, 64, 128, 256, 512)),
    "resnet50": (models.resnet50, models.ResNet50_Weights.IMAGENET1K_V1, (64, 256, 512, 1024, 2048)),
}
SUPPORTED_ENCODERS = tuple(_ENCODERS)
DEFAULT_ENCODER = "resnet34"
DEFAULT_ASPP_RATES = (6, 12, 18)
SKIP_LEVELS = ("layer3", "layer2", "layer1", "stem")  # order the decoder consumes them in


def encoder_channels(encoder: str) -> tuple[int, int, int, int, int]:
    if encoder not in _ENCODERS:
        raise ValueError(f"Unknown encoder {encoder!r}. Choose one of {SUPPORTED_ENCODERS}.")
    return _ENCODERS[encoder][2]


class ChannelAttention(nn.Module):
    """
    "CA" block: which feature channels matter for this image?

    Global average pool and global max pool -> the same small MLP (1x1 convs,
    reduction ratio `reduction`) -> add -> sigmoid -> one weight per channel,
    multiplied back onto the features. Optionally followed by the CBAM spatial
    branch (7x7 conv over the channel-wise mean and max), off by default.
    """

    def __init__(self, channels: int, reduction: int = 16, use_spatial: bool = False):
        super().__init__()
        hidden = max(channels // reduction, 8)
        self.mlp = nn.Sequential(
            nn.Conv2d(channels, hidden, 1, bias=False),
            nn.ReLU(inplace=True),
            nn.Conv2d(hidden, channels, 1, bias=False),
        )
        self.use_spatial = use_spatial
        if use_spatial:
            self.spatial = nn.Conv2d(2, 1, kernel_size=7, padding=3, bias=False)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        avg = self.mlp(F.adaptive_avg_pool2d(x, 1))
        mx = self.mlp(F.adaptive_max_pool2d(x, 1))
        x = x * torch.sigmoid(avg + mx)
        if self.use_spatial:
            s = torch.cat([x.mean(dim=1, keepdim=True), x.amax(dim=1, keepdim=True)], dim=1)
            x = x * torch.sigmoid(self.spatial(s))
        return x


class ASPP(nn.Module):
    """
    Pyramid pooling bridge (Atrous Spatial Pyramid Pooling, DeepLab v3 style).

    Five parallel branches look at the deepest features at different scales:
    one 1x1 conv, three 3x3 atrous convs (dilation = `rates`) and one
    image-level pooling branch. They are concatenated and fused by a 1x1 conv.

    Note: at stride 32 a 256 px image gives only an 8x8 map, so large rates
    such as 18 mostly see padding. Small rates such as (1, 2, 4) are offered
    too; choose between them with VALIDATION Dice only.
    """

    def __init__(self, in_ch: int, out_ch: int = 256, rates=DEFAULT_ASPP_RATES, dropout: float = 0.3):
        super().__init__()
        rates = tuple(int(r) for r in rates)
        if len(rates) != 3:
            raise ValueError(f"ASPP needs exactly 3 atrous rates, got {rates}")
        self.rates = rates

        def branch(kernel: int, dilation: int) -> nn.Sequential:
            pad = 0 if kernel == 1 else dilation
            return nn.Sequential(
                nn.Conv2d(in_ch, out_ch, kernel, padding=pad, dilation=dilation, bias=False),
                nn.BatchNorm2d(out_ch),
                nn.ReLU(inplace=True),
            )

        self.branches = nn.ModuleList([branch(1, 1)] + [branch(3, r) for r in rates])
        # Image-level branch: no BatchNorm, because after global pooling there is a
        # single value per channel and BN would fail for a training batch of 1.
        self.image_pool = nn.Sequential(
            nn.AdaptiveAvgPool2d(1),
            nn.Conv2d(in_ch, out_ch, 1, bias=True),
            nn.ReLU(inplace=True),
        )
        self.project = nn.Sequential(
            nn.Conv2d(out_ch * 5, out_ch, 1, bias=False),
            nn.BatchNorm2d(out_ch),
            nn.ReLU(inplace=True),
            nn.Dropout(dropout),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        size = x.shape[-2:]
        outs = [b(x) for b in self.branches]
        outs.append(F.interpolate(self.image_pool(x), size=size, mode="bilinear", align_corners=False))
        return self.project(torch.cat(outs, dim=1))


class AttentionGate(nn.Module):
    """
    "A" circle: an additive attention gate on a skip connection (Attention U-Net).

    x = skip features from the encoder, g = gating signal from the decoder level
    below (coarser, but knows more about *what* is a lesion). The gate computes a
    coefficient alpha in [0, 1] for every pixel and returns x * alpha, so the
    decoder receives lesion regions and suppressed background.
    """

    def __init__(self, x_channels: int, g_channels: int, inter_channels: int | None = None):
        super().__init__()
        inter = inter_channels or max(x_channels // 2, 16)
        self.w_x = nn.Sequential(nn.Conv2d(x_channels, inter, 1, bias=False), nn.BatchNorm2d(inter))
        self.w_g = nn.Sequential(nn.Conv2d(g_channels, inter, 1, bias=False), nn.BatchNorm2d(inter))
        self.psi = nn.Sequential(nn.Conv2d(inter, 1, 1, bias=True), nn.BatchNorm2d(1), nn.Sigmoid())

    def forward(self, x: torch.Tensor, g: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        g = F.interpolate(g, size=x.shape[-2:], mode="bilinear", align_corners=False)
        alpha = self.psi(F.relu(self.w_x(x) + self.w_g(g), inplace=False))
        return x * alpha, alpha


class _DecoderBlock(nn.Module):
    """"D" block: upsample to the skip size, concatenate the (gated) skip, conv-BN-ReLU x2, dropout."""

    def __init__(self, in_ch: int, skip_ch: int, out_ch: int, dropout: float = 0.0):
        super().__init__()
        self.conv = _ConvBlock(in_ch + skip_ch, out_ch)
        self.dropout = nn.Dropout2d(dropout) if dropout > 0 else nn.Identity()

    def forward(self, x: torch.Tensor, skip: torch.Tensor) -> torch.Tensor:
        x = F.interpolate(x, size=skip.shape[-2:], mode="bilinear", align_corners=False)
        return self.dropout(self.conv(torch.cat([x, skip], dim=1)))


class AttentionResUNet(nn.Module):
    def __init__(
        self,
        encoder: str = DEFAULT_ENCODER,
        pretrained_encoder: bool = True,
        decoder_channels=(256, 128, 64, 32),
        use_attention_gates: bool = True,
        use_channel_attention: bool = True,
        use_spatial_attention: bool = False,
        use_aspp: bool = True,
        aspp_rates=DEFAULT_ASPP_RATES,
        aspp_out_channels: int = 256,
        aspp_dropout: float = 0.3,
        decoder_dropout: float = 0.2,
        head_dropout: float = 0.1,
        ca_reduction: int = 16,
    ):
        super().__init__()
        builder, weights, chans = _ENCODERS[encoder] if encoder in _ENCODERS else (None, None, None)
        if builder is None:
            raise ValueError(f"Unknown encoder {encoder!r}. Choose one of {SUPPORTED_ENCODERS}.")
        decoder_channels = tuple(int(c) for c in decoder_channels)
        if len(decoder_channels) != 4:
            raise ValueError(f"decoder_channels needs 4 values, got {decoder_channels}")

        self.encoder_name = encoder
        self.use_attention_gates = use_attention_gates
        self.use_channel_attention = use_channel_attention
        self.use_aspp = use_aspp

        backbone = builder(weights=weights if pretrained_encoder else None)
        self.encoder = nn.ModuleDict({
            "stem": nn.Sequential(backbone.conv1, backbone.bn1, backbone.relu),
            "pool": backbone.maxpool,
            "layer1": backbone.layer1,
            "layer2": backbone.layer2,
            "layer3": backbone.layer3,
            "layer4": backbone.layer4,
        })
        c0, c1, c2, c3, c4 = chans

        self.channel_attention = (
            ChannelAttention(c4, reduction=ca_reduction, use_spatial=use_spatial_attention)
            if use_channel_attention else nn.Identity()
        )
        if use_aspp:
            self.bridge = ASPP(c4, aspp_out_channels, rates=aspp_rates, dropout=aspp_dropout)
        else:
            self.bridge = _ConvBlock(c4, aspp_out_channels)  # plain U-Net bottleneck
        bridge_ch = aspp_out_channels

        d4, d3, d2, d1 = decoder_channels
        skip_chs = {"layer3": c3, "layer2": c2, "layer1": c1, "stem": c0}
        gate_g_chs = {"layer3": bridge_ch, "layer2": d4, "layer1": d3, "stem": d2}
        if use_attention_gates:
            self.gates = nn.ModuleDict({k: AttentionGate(skip_chs[k], gate_g_chs[k]) for k in SKIP_LEVELS})
        else:
            self.gates = None

        self.dec4 = _DecoderBlock(bridge_ch, c3, d4, decoder_dropout)  # s32 -> s16
        self.dec3 = _DecoderBlock(d4, c2, d3, decoder_dropout)         # s16 -> s8
        self.dec2 = _DecoderBlock(d3, c1, d2, decoder_dropout)         # s8  -> s4
        self.dec1 = _DecoderBlock(d2, c0, d1, decoder_dropout)         # s4  -> s2
        self.head_dropout = nn.Dropout2d(head_dropout) if head_dropout > 0 else nn.Identity()
        self.head = nn.Conv2d(d1, 1, kernel_size=1)

        # Set `return_attention = True` (eval only) to keep the last attention maps for figures.
        self.return_attention = False
        self.last_attention_maps: dict[str, torch.Tensor] = {}

    # Same API as LesionUNet so train.py's two-phase training works unchanged.
    def encoder_parameters(self):
        return self.encoder.parameters()

    def set_encoder_trainable(self, trainable: bool) -> None:
        for p in self.encoder.parameters():
            p.requires_grad = trainable

    def _skip(self, name: str, x: torch.Tensor, g: torch.Tensor) -> torch.Tensor:
        if self.gates is None:
            return x
        gated, alpha = self.gates[name](x, g)
        if self.return_attention:
            self.last_attention_maps[name] = alpha.detach()
        return gated

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        in_size = x.shape[-2:]
        if self.return_attention:
            self.last_attention_maps = {}
        enc = self.encoder
        s2 = enc["stem"](x)
        s4 = enc["layer1"](enc["pool"](s2))
        s8 = enc["layer2"](s4)
        s16 = enc["layer3"](s8)
        s32 = enc["layer4"](s16)

        b = self.bridge(self.channel_attention(s32))
        y = self.dec4(b, self._skip("layer3", s16, b))
        y = self.dec3(y, self._skip("layer2", s8, y))
        y = self.dec2(y, self._skip("layer1", s4, y))
        y = self.dec1(y, self._skip("stem", s2, y))
        y = F.interpolate(y, size=in_size, mode="bilinear", align_corners=False)
        return self.head(self.head_dropout(y))
