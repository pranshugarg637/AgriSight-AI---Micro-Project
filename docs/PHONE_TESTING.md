# Testing AgriSight on a real phone (Windows laptop + Android/iPhone)

Why phones failed before, in one line each:

1. The app called `http://localhost:5000`. On a phone, "localhost" is the
   phone itself, so every request failed. **Fixed:** the app now calls `/api`
   on its own address and the dev server forwards it to the backend.
2. Phones only allow the **camera and location on secure (https://) pages**.
   **Fixed:** the dev server can serve HTTPS (`DEV_HTTPS=1`).
3. The backend refused requests from the phone's address (CORS) and the login
   cookie needed HTTPS. **Fixed:** in development, private Wi-Fi addresses are
   allowed and the cookie is "secure only when the page is secure".

Nothing here needs a paid service or an app store.

---

## Part A — One-time setup (about 10 minutes)

**Step 1. Put the laptop and the phone on the same Wi-Fi.**
A phone hotspot also works: turn on the hotspot on the phone and connect the
laptop to it. College Wi-Fi often blocks phone-to-laptop traffic; if Part C
fails on college Wi-Fi, use a hotspot.

**Step 2. Find the laptop's Wi-Fi address.**
1. Press the Windows key, type `cmd`, press Enter.
2. Type `ipconfig` and press Enter.
3. Under **Wireless LAN adapter Wi-Fi**, find **IPv4 Address**, for example
   `192.168.1.20`. Write it down. Below it is called `LAPTOP-IP`.

**Step 3. Turn on HTTPS for the dev server.**
1. Open the folder `D:\MicroProject\frontend` in File Explorer.
2. If there is no file called `.env`, copy `.env.example` and rename the copy to
   `.env`.
3. Open `.env` in Notepad and make these lines look exactly like this:
   ```
   VITE_BACKEND_URL=
   DEV_BACKEND_URL=http://localhost:5000
   DEV_HTTPS=1
   DEV_HOST=
   ```
   `VITE_BACKEND_URL` must be **empty**. If it says `http://localhost:5000`,
   delete that text — this was the main reason phones failed.
4. Save the file.

**Step 4. Check the backend settings.** Open `D:\MicroProject\.env` in
Notepad and check:
```
ENV=development
COOKIE_SECURE=auto
CORS_ALLOW_LAN=true
PROVIDER_USER_AGENT=AgriSightAI/2.0 (college project; contact: YOUR-EMAIL@gmail.com)
```
(If a line is missing, add it. Put your real e-mail in the last line — free
weather and map services block the placeholder.)

**Step 5. Allow the dev server through Windows Firewall.**
The first time you run `npm run dev` (Part B), Windows shows a box
"Windows Defender Firewall has blocked some features of Node.js". Tick
**Private networks** and click **Allow access**. If you missed it:
1. Press the Windows key, type `Allow an app through Windows Firewall`, open it.
2. Click **Change settings**, find **Node.js JavaScript Runtime**, tick
   **Private**, click **OK**.
3. Make sure your Wi-Fi is a **Private** network: Settings → Network &
   internet → Wi-Fi → (your network) → Network profile type → **Private**.

---

## Part B — Start the app (every time)

Open **three** Command Prompt windows (Windows key → `cmd` → Enter, three
times). Leave all three open.

**Window 1 — ML service**
```
cd /d D:\MicroProject\ml-service
venv\Scripts\activate
uvicorn app.main:app --port 8000
```
Wait for `Application startup complete`.

**Window 2 — backend**
```
cd /d D:\MicroProject\backend
npm run dev
```
Wait for a line saying it is listening on port 5000.

**Window 3 — frontend**
```
cd /d D:\MicroProject\frontend
npm run dev
```
It prints two addresses. The one you need on the phone is the **Network** one,
for example `https://192.168.1.20:5173/`.

(Optional, for written explanations: a fourth window with `ollama serve`.)

---

## Part C — Open it on the phone

1. On the phone, open **Chrome** (Android) or **Safari** (iPhone).
2. Type `https://LAPTOP-IP:5173/check` — for example
   `https://192.168.1.20:5173/check`. Don't forget `https://` and `:5173`.
3. The browser warns "Your connection is not private". This is expected: the
   certificate is made by your own laptop, not bought.
   - Chrome: tap **Advanced** → **Proceed to 192.168.1.20 (unsafe)**.
   - Safari: tap **Show Details** → **visit this website** → **Visit Website**.
4. The **Connection check** page opens. Each line shows Working / Not
   working and what to do:
   - **Secure page** — must be Working. If not, you opened `http://`.
   - **App server** — must be Working. If not: is Window 2 still running? Is
     the firewall allowed (Part A, Step 5)?
   - **Disease model** — must be Working. If not, look at Window 1 for errors.
   - **Local AI writer** — only needed for written explanations.
   - Tap **Test camera** and **Test location** and allow both when asked.
5. Tap **Back to Farmer Mode** and try a real leaf.

---

## Part D — What to test on the phone (write down the results)

| # | Test | What should happen |
|---|---|---|
| 1 | Take a photo of a real leaf in daylight | Photo is taken automatically, or after 8 s the hint "Press the big button to take the photo" appears |
| 2 | Same, indoors in low light | Torch button appears (Android Chrome); photo still works |
| 3 | Turn Wi-Fi off just before the result | "Try again / Save and check later / Take a new photo" screen, nothing lost |
| 4 | Choose a photo from the gallery instead | Works the same way |
| 5 | Photo of a hand / wall / soil | Should **not** get a confident disease (only true after `fit_all` is run, see HUMAN_TODO) |
| 6 | Tap **Weather for my place** | 7-day table, source and "Updated …" time; if the service is down a clear message, never a blank card |
| 7 | **Help near me** with location on | Shops / offices list, **and always** the Kisan Call Centre number 1800-180-1551 and the KVK finder link |
| 8 | Help near me with location refused, typing your village | Same as 7 |
| 9 | Hindi | Switch language; all farmer screens readable |
| 10 | Feedback buttons under the answer | "Thanks" message |

Phone model, Android/iOS version, browser and the result of each row go in
`docs/PROGRESS.md` under "Real-phone testing". These tests have **not been
done yet** — the build environment had no phone.

---

## Part E — If photos are not taken automatically (tuning, optional)

The automatic capture uses sharpness/brightness/leaf-size thresholds that were
set without a real phone. To record what your phone actually sees:

1. Open `https://LAPTOP-IP:5173/farmer?debug=1` once (the phone remembers it;
   `?debug=0` turns it off).
2. A small overlay shows the live numbers. Tap **Record metrics**, point at a
   few good and bad leaves for ~20 s, tap **Stop and download**.
3. Send the downloaded `.json` file to the laptop. The numbers show where the
   thresholds should be; nothing changes automatically.

---

## Common problems

| Problem | Fix |
|---|---|
| Page does not open at all on the phone | Same Wi-Fi? Firewall allowed (Part A Step 5)? Try a phone hotspot. Typed `https://` and `:5173`? |
| "Secure page: Not working" | You opened `http://...`. Use `https://...`. |
| "App server: Not working" | Backend window closed or crashed — run `npm run dev` in `backend` again. |
| Camera says permission refused | Chrome: tap the lock/ⓘ icon left of the address → Permissions → Camera → Allow. Safari: Settings → Safari → Camera → Allow. |
| Login works on laptop but not on phone | Check `COOKIE_SECURE=auto` and `ENV=development` in the root `.env`, restart the backend. |
| Weather / shops say "network" or "dns" | The laptop has no internet or the network blocks these sites. Run `cd backend && npm run smoke-providers` on the laptop to see which one. |
| Laptop IP changed (new day / new Wi-Fi) | Run `ipconfig` again and use the new address. |

For a permanent setup (not just testing) use `docker compose up --build` with
a real HTTPS certificate in front of nginx; the self-signed dev certificate is
only for testing.
