# Run Market Screener on a Synology NAS

The NAS runs the app all the time and scans on a schedule. Write-ups still run on Ollama
on your PC, which the NAS reaches over your home network. When the PC is off, scans still
happen and save that morning's prices and news; open the scan later and choose **Research
remaining** to write up the saved news.

You need a Synology model that can install **Container Manager** from Package Center. That
covers most "+" models (DS220+, DS920+, DS923+ and so on), not the "j" models.

## 1. Let the NAS reach Ollama on your PC

Ollama only accepts connections from the PC itself until you change it.

1. Make Ollama listen on the network. In PowerShell:

   ```powershell
   setx OLLAMA_HOST 0.0.0.0
   ```

   Then quit Ollama from the system tray and start it again.

2. Allow it through Windows Firewall, only from your home network and Tailscale
   (100.64.0.0/10, used when the NAS is somewhere else). In PowerShell **as
   administrator**:

   ```powershell
   New-NetFirewallRule -DisplayName "Ollama (home network and Tailscale)" -Direction Inbound -Protocol TCP -LocalPort 11434 -RemoteAddress LocalSubnet,100.64.0.0/10 -Action Allow
   ```

3. Find the PC's address with `ipconfig` (the IPv4 address, such as `192.168.1.20`). In your
   router, reserve that address for the PC so it does not change.

4. Check it from another device: open `http://192.168.1.20:11434` (your address). It should
   say "Ollama is running".

Anyone on your home network can now use Ollama on your PC. Ollama has no password, so do
this only on a network you trust, and never forward port 11434 on your router.

## 2. Put the app on the NAS

1. In File Station, make a folder such as `docker/market-screener`. Copy these from the
   project into it: `Dockerfile`, `compose.yaml`, `.env.example`, `pyproject.toml`,
   `uv.lock`, `launch.py` and the `market_screener` folder. (Or download the repository as a
   ZIP from GitHub and extract it there.)
2. Inside it, make an empty folder named `data`. History and settings are kept there.
3. Copy `.env.example` to `.env` and edit it (the Text Editor package works):
   - `PUID` and `PGID`: your NAS user and group, so the app can write to `data`. Over SSH,
     `id` shows them (`uid=1026(you) gid=100(users)`). 1026 and 100 are usual for the
     first account made on the NAS.
   - `SCAN_TIMES`: weekday scan times in New York time, between 04:00 and 09:30.
   - `FIRECRAWL_KEY`: your Firecrawl key, if you use web search.

   `.env` holds your key in plain text, so keep this folder private to your account.
4. In Container Manager, choose **Project > Create**. Name it `market-screener`, set the
   path to the folder above, and choose to use the existing `compose.yaml`. Build it. The
   first build takes a few minutes.
5. Open `http://<nas-address>:8501` from any device on your home network.

## 3. Connect it to Ollama

In the app, open **Connections**, set **Ollama address** to your PC's address, such as
`http://192.168.1.20:11434`, pick the model and choose **Save connection**. Your scan
settings live on the NAS, separate from the desktop app, so set them under **Scan
settings** too.

## How the schedule works

The project runs two containers from the same image: `web` (the app) and `scheduler`
(scans at `SCAN_TIMES` on weekdays, New York time, with write-ups if they are on in Scan
settings). Scans appear on the Scan page like any other. Market holidays are not skipped;
those scans simply find no fresh prices.

To see what a scheduled scan did, open Container Manager > Project > market-screener >
`scheduler` > Log. "Write-ups skipped" means Ollama on the PC could not be reached.

Each scan can use up to your Firecrawl credit cap (Scan settings), so three scans a day
can use three times that.

## Updating

Replace the files in the project folder with the new version (keep `data` and `.env`),
then in Container Manager stop the project, choose **Build**, and start it again. History
and settings stay in `data`.

## Use it on your phone, from anywhere

The app has no login, so never forward port 8501 on a router. Use Tailscale instead: a
free private network between your own devices, where nothing is open to the internet.

1. **NAS owner:** install **Tailscale** from Package Center and sign in.
2. **NAS owner:** in the Tailscale admin console, open **Machines**, choose the NAS,
   **Share**, and invite your Tailscale account. Only that one device is shared.
3. **You:** install the Tailscale app on your phone, sign in, and accept the share.
4. **You:** open `http://<nas-name>:8501` on the phone (the NAS's name or 100.x address
   from the Tailscale app). In the browser's menu, choose **Add to Home Screen** so it
   opens like an app.

On a phone the tables keep the columns that fit (symbol, gap, price, status); tap a mover
to read its write-up below the table.

### When the NAS is not in your home

The NAS then reaches Ollama on your PC through Tailscale too:

1. Install Tailscale on your PC and sign in with your account.
2. In the Tailscale admin console, share **your PC** with the NAS owner's account, and
   have them accept it. (Sharing works one way, so each side shares its own device.)
3. In the app, set **Ollama address** in Connections to your PC's Tailscale address, such
   as `http://100.101.1.2:11434`. Step 1 of this guide already allows Tailscale addresses
   through the firewall.

Write-ups run whenever your PC is on and connected to Tailscale. When it is off, scans
still run and save prices and that morning's news; open the scan later and choose
**Research remaining**.

## If something goes wrong

- **The app cannot save settings or scans**: `PUID`/`PGID` do not match the owner of
  `data`. Check them with `id` over SSH, then rebuild the project.
- **Connections says it cannot reach Ollama**: check step 1. From another device,
  `http://<pc-address>:11434` must say "Ollama is running".
- **"Use an Ollama address on this computer or your home network"**: the app only sends
  write-up prompts to private addresses (192.168.x.x, 10.x.x.x, 172.16-31.x.x, Tailscale
  100.x.x.x, or names such as `my-pc` or `my-pc.local`), never to the internet.
