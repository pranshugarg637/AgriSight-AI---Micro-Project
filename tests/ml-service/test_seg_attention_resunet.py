"""Attention ResNet U-Net: shapes, blocks, flags, regularisation, factory/config round trip, serving."""
import json

import pytest
import torch
import torch.nn as nn

from app.segmentation.attention_resunet import ASPP, AttentionGate, AttentionResUNet, ChannelAttention
from app.segmentation.losses import BCEFocalTverskyLoss, build_loss, focal_tversky_loss
from app.segmentation.model import (
    ARCH_ATTN_RESUNET, LesionUNet, build_seg_model, build_seg_model_from_config, count_parameters,
)
from app.segmentation.regularization import conv_weights, l1_penalty, optimizer_param_groups

FLAG_COMBOS = {
    "B_plain": dict(use_attention_gates=False, use_channel_attention=False, use_aspp=False),
    "C_gates": dict(use_attention_gates=True, use_channel_attention=False, use_aspp=False),
    "D_gates_ca": dict(use_attention_gates=True, use_channel_attention=True, use_aspp=False),
    "E_full": dict(use_attention_gates=True, use_channel_attention=True, use_aspp=True),
}


@pytest.fixture(scope="module")
def full_model():
    torch.manual_seed(0)
    return build_seg_model(ARCH_ATTN_RESUNET, pretrained_encoder=False)


@pytest.mark.parametrize("shape", [(2, 3, 64, 64), (1, 3, 256, 256), (1, 3, 70, 90)])
def test_forward_shape_matches_input(full_model, shape):
    full_model.eval()
    with torch.no_grad():
        assert full_model(torch.randn(*shape)).shape == (shape[0], 1, shape[2], shape[3])


@pytest.mark.parametrize("name", sorted(FLAG_COMBOS))
def test_every_ablation_flag_combination_runs(name):
    model = build_seg_model(ARCH_ATTN_RESUNET, pretrained_encoder=False, **FLAG_COMBOS[name]).eval()
    with torch.no_grad():
        assert model(torch.randn(1, 3, 64, 64)).shape == (1, 1, 64, 64)
    assert (model.gates is not None) == FLAG_COMBOS[name]["use_attention_gates"]
    assert isinstance(model.channel_attention, ChannelAttention) == FLAG_COMBOS[name]["use_channel_attention"]
    assert isinstance(model.bridge, ASPP) == FLAG_COMBOS[name]["use_aspp"]


@pytest.mark.parametrize("encoder", ["resnet18", "resnet50"])
def test_other_encoders(encoder):
    model = build_seg_model(ARCH_ATTN_RESUNET, pretrained_encoder=False, encoder=encoder).eval()
    with torch.no_grad():
        assert model(torch.randn(1, 3, 64, 64)).shape == (1, 1, 64, 64)


def test_unknown_encoder_and_arch_are_rejected():
    with pytest.raises(ValueError):
        build_seg_model(ARCH_ATTN_RESUNET, pretrained_encoder=False, encoder="resnet32")
    with pytest.raises(ValueError):
        build_seg_model("unet_vgg", pretrained_encoder=False)
    with pytest.raises(ValueError):
        build_seg_model(ARCH_ATTN_RESUNET, pretrained_encoder=False, not_a_flag=True)


def test_attention_gate_shape_and_coefficients_in_unit_range():
    gate = AttentionGate(x_channels=32, g_channels=64).eval()
    x, g = torch.randn(2, 32, 16, 16), torch.randn(2, 64, 8, 8)
    with torch.no_grad():
        out, alpha = gate(x, g)
    assert out.shape == x.shape
    assert alpha.shape == (2, 1, 16, 16)
    assert float(alpha.min()) >= 0.0 and float(alpha.max()) <= 1.0


def test_channel_attention_and_aspp_shapes():
    x = torch.randn(2, 512, 8, 8)
    assert ChannelAttention(512).eval()(x).shape == x.shape
    assert ChannelAttention(512, use_spatial=True).eval()(x).shape == x.shape
    for rates in ((6, 12, 18), (1, 2, 4)):
        assert ASPP(512, 256, rates=rates).eval()(x).shape == (2, 256, 8, 8)
    with pytest.raises(ValueError):
        ASPP(512, 256, rates=(1, 2))


def test_aspp_image_pool_branch_trains_with_batch_of_one():
    aspp = ASPP(64, 32).train()
    aspp(torch.randn(1, 64, 4, 4)).sum().backward()  # the BN-free pooling branch must not fail


def test_freeze_and_unfreeze_encoder():
    model = build_seg_model(ARCH_ATTN_RESUNET, pretrained_encoder=False, freeze_encoder=True)
    assert all(not p.requires_grad for p in model.encoder.parameters())
    assert all(p.requires_grad for p in model.head.parameters())
    assert all(p.requires_grad for p in model.bridge.parameters())
    model.set_encoder_trainable(True)
    assert all(p.requires_grad for p in model.encoder.parameters())


def test_dropout_is_off_in_eval_mode():
    model = build_seg_model(ARCH_ATTN_RESUNET, pretrained_encoder=False, decoder_dropout=0.5, head_dropout=0.5,
                            aspp_dropout=0.5).eval()
    x = torch.randn(1, 3, 64, 64)
    with torch.no_grad():
        assert torch.equal(model(x), model(x))
    model.train()
    with torch.no_grad():
        assert not torch.equal(model(x), model(x))  # dropout active while training


def test_attention_maps_only_kept_when_asked(full_model):
    full_model.eval()
    with torch.no_grad():
        full_model(torch.randn(1, 3, 64, 64))
        assert full_model.last_attention_maps == {}
        full_model.return_attention = True
        full_model(torch.randn(1, 3, 64, 64))
    full_model.return_attention = False
    maps = full_model.last_attention_maps
    assert set(maps) == {"stem", "layer1", "layer2", "layer3"}
    assert maps["stem"].shape[-2:] == (32, 32) and maps["layer3"].shape[-2:] == (4, 4)
    assert all(not m.requires_grad for m in maps.values())
    full_model.last_attention_maps = {}


def test_weight_decay_groups_exclude_batchnorm_and_bias():
    model = build_seg_model(ARCH_ATTN_RESUNET, pretrained_encoder=False)
    groups = optimizer_param_groups(model, 1e-4)
    decay = {id(p) for p in groups[0]["params"]}
    assert groups[0]["weight_decay"] == 1e-4 and groups[1]["weight_decay"] == 0.0
    for m in model.modules():
        if isinstance(m, nn.BatchNorm2d):
            assert id(m.weight) not in decay and id(m.bias) not in decay
        if isinstance(m, nn.Conv2d):
            assert id(m.weight) in decay
            if m.bias is not None:
                assert id(m.bias) not in decay
    n_grouped = sum(len(g["params"]) for g in groups)
    assert n_grouped == len([p for p in model.parameters() if p.requires_grad])


def test_weight_decay_groups_skip_frozen_parameters():
    model = build_seg_model(ARCH_ATTN_RESUNET, pretrained_encoder=False, freeze_encoder=True)
    grouped = {id(p) for g in optimizer_param_groups(model, 1e-4) for p in g["params"]}
    assert not any(id(p) in grouped for p in model.encoder.parameters())


@torch.no_grad()
def test_l1_penalty_counts_conv_weights_only():
    model = build_seg_model(ARCH_ATTN_RESUNET, pretrained_encoder=False)
    assert float(l1_penalty(model, 0.0)) == 0.0
    expected = sum(float(w.abs().sum()) for w in conv_weights(model))
    assert float(l1_penalty(model, 1e-3)) == pytest.approx(1e-3 * expected, rel=1e-4)
    for m in model.modules():  # changing BN / bias must not change the penalty
        if isinstance(m, nn.BatchNorm2d):
            nn.init.constant_(m.weight, 5.0)
    assert float(l1_penalty(model, 1e-3)) == pytest.approx(1e-3 * expected, rel=1e-4)


def test_focal_tversky_prefers_correct_masks():
    target = torch.zeros(2, 1, 16, 16)
    target[:, :, 4:8, 4:8] = 1
    good = (target * 2 - 1) * 10
    assert float(focal_tversky_loss(good, target)) < 0.1
    assert float(focal_tversky_loss(-good, target)) > 0.9
    assert isinstance(build_loss("bce_focal_tversky"), BCEFocalTverskyLoss)
    with pytest.raises(ValueError):
        build_loss("nope")


@pytest.mark.slow
def test_one_training_step_reduces_loss():
    torch.manual_seed(0)
    model = build_seg_model(ARCH_ATTN_RESUNET, pretrained_encoder=False, decoder_dropout=0.0, head_dropout=0.0,
                            aspp_dropout=0.0)
    x = torch.randn(4, 3, 64, 64)
    y = (torch.rand(4, 1, 64, 64) > 0.7).float()
    opt = torch.optim.AdamW(optimizer_param_groups(model, 1e-4), lr=1e-3)
    crit = build_loss("bce_dice")
    first = None
    for _ in range(5):
        opt.zero_grad()
        loss = crit(model(x), y)
        loss.backward()
        opt.step()
        first = first if first is not None else loss.item()
    assert loss.item() < first


# --- factory / config round trip ---------------------------------------------------

def test_old_config_without_variant_loads_original_unet():
    old_cfg = {"task": "lesion_segmentation", "architecture": "unet", "encoder": "mobilenet_v2", "image_size": 256}
    model = build_seg_model_from_config(old_cfg)
    assert isinstance(model, LesionUNet)
    model.load_state_dict(build_seg_model(pretrained_encoder=False).state_dict(), strict=True)


def test_new_config_round_trip_is_strict():
    kwargs = dict(encoder="resnet18", use_aspp=False, decoder_dropout=0.1, head_dropout=0.0, aspp_dropout=0.2,
                  aspp_rates=[1, 2, 4], use_attention_gates=True, use_channel_attention=True)
    original = build_seg_model(ARCH_ATTN_RESUNET, pretrained_encoder=False, **kwargs)
    cfg = json.loads(json.dumps({"architecture_variant": ARCH_ATTN_RESUNET, "encoder": "resnet18",
                                 "arch_kwargs": kwargs}))
    rebuilt = build_seg_model_from_config(cfg)
    assert isinstance(rebuilt, AttentionResUNet)
    rebuilt.load_state_dict(original.state_dict(), strict=True)
    assert count_parameters(rebuilt) == count_parameters(original)


def test_serving_loads_an_attention_checkpoint(tmp_path):
    from PIL import Image

    from app.config import get_settings
    from app.segmentation.inference import SegmentationService, reset_segmentation_service_for_tests
    from seg_fakes import make_pair

    s = get_settings()
    s.SEG_MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    kwargs = dict(encoder="resnet18")
    torch.save(build_seg_model(ARCH_ATTN_RESUNET, pretrained_encoder=False, **kwargs).state_dict(), s.SEG_MODEL_PATH)
    s.SEG_CONFIG_PATH.write_text(json.dumps({"architecture_variant": ARCH_ATTN_RESUNET, "encoder": "resnet18",
                                             "arch_kwargs": kwargs, "image_size": 64, "threshold": 0.5,
                                             "model_version": "test"}))
    try:
        reset_segmentation_service_for_tests()
        service = SegmentationService.get_instance()
        assert service.is_ready(), service.status()
        assert service.status()["seg_model_architecture"] == ARCH_ATTN_RESUNET
        outcome = service.analyse(Image.fromarray(make_pair(96)[0]))
        assert outcome.status == "success" and outcome.lesion_mask.shape == (64, 64)
    finally:
        for p in (s.SEG_MODEL_PATH, s.SEG_CONFIG_PATH):
            p.unlink(missing_ok=True)
        reset_segmentation_service_for_tests()
