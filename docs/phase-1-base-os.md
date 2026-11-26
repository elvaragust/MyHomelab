# Phase 1 — Base OS & Access

Goal: Debian 13 on the SSD, reachable from the laptop over SSH (keys only) and Tailscale.

## 1. Make the USB stick (on Windows)

1. Download **Ventoy** (ventoy.net) and install it to a USB stick (≥ 4 GB — this **wipes the stick**).
2. Copy these ISO files onto the stick (just drag them in):
   - Debian 13 netinst: `debian-13.x.x-amd64-netinst.iso` from debian.org
   - Memtest86+: the ISO from memtest.org

## 2. BIOS settings (F1 at the Lenovo logo)

| Setting | Value | Why |
|---|---|---|
| After Power Loss | **Power On** | Server comes back after a power cut |
| Secure Boot | **Disabled** | Avoids Ventoy/driver-signing friction |
| Boot mode | UEFI | |
| SATA mode | AHCI | |
| iGPU (IGD) | Enabled / primary display | Jellyfin uses QuickSync (P4000 removed) |

## 3. Memtest86+ (overnight)

Boot the USB (F12 at the logo for the boot menu) → Memtest86+ → let it run ≥ 1 full pass.
**Any error = stop and replace RAM before continuing.**

## 4. Install Debian

Server must be **plugged into the router with a cable**.

| Installer step | Choice |
|---|---|
| Install type | Graphical install |
| Language / location / keyboard | English / Iceland / Icelandic (or your preference) |
| Hostname | `homelab` (your choice) |
| Domain name | leave empty |
| Root password | **leave empty** → your user gets `sudo` |
| User | your username + strong password |
| Partitioning | Guided – use entire disk → **select the Samsung SSD (500 GB)** → all files in one partition |
| ⚠️ | **Do NOT pick the 4 TB Seagate.** Double-check the disk size before confirming. |
| Software selection | **Uncheck** "Debian desktop environment" and "GNOME". **Check** "SSH server" + "standard system utilities" |
| GRUB | Install to the SSD |

After reboot, log in on the console and find the IP + MAC:

```bash
ip -br addr      # IP address of the ethernet interface (e.g. enp0s31f6)
ip -br link      # MAC address — use this for the router's DHCP reservation
```

**Router:** create a DHCP reservation for that MAC so the IP never changes.

## 5. SSH keys from the laptop (in WSL)

```bash
# Only if you don't already have a key:
ssh-keygen -t ed25519 -C "laptop"

ssh-copy-id <user>@<server-ip>
ssh <user>@<server-ip>          # should log in without asking for the password
```

Then on the server, lock SSH down:

```bash
sudo tee /etc/ssh/sshd_config.d/10-hardening.conf >/dev/null <<'EOF'
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
EOF
sudo systemctl reload ssh
```

**Before closing your current session**, open a second terminal and confirm `ssh <user>@<server-ip>` still works.

## 6. Packages, repos, auto security updates

Enable `contrib non-free` (needed for the Intel media driver later). Edit whichever exists:
- `/etc/apt/sources.list.d/debian.sources` → set `Components: main contrib non-free non-free-firmware`
- or `/etc/apt/sources.list` → append `contrib non-free non-free-firmware` to each line

```bash
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y git curl vim htop tmux smartmontools hdparm lm-sensors \
                    unattended-upgrades apt-listchanges
sudo dpkg-reconfigure -plow unattended-upgrades   # answer Yes
```

## 7. Tailscale

On the server:

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
```

Open the printed login link and approve. Then:
- Install Tailscale on the **laptop (Windows)** — WSL uses Windows' network, so SSH from WSL works through it.
- In the Tailscale admin console: **disable key expiry** for the server.
- Test: `ssh <user>@homelab` (MagicDNS name) from the laptop.

## 8. Start the disk health tests

```bash
lsblk -o NAME,SIZE,MODEL                  # identify /dev/sdX for each drive
sudo smartctl -t long /dev/sdX            # 4 TB: ~8–10 h; SSD: minutes
sudo smartctl -a /dev/sdX                 # check results afterwards
```

## Done when

- [ ] `ssh <user>@homelab` works from the laptop over Tailscale, no password prompt
- [ ] Password SSH login is refused
- [ ] Server has a reserved IP on the router
- [ ] `sudo unattended-upgrade --dry-run` runs without errors
- [ ] SMART long tests started (results pasted back for review)
