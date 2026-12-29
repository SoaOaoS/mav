[Unit]
Description=Mav — agent runner (Claude Code and Codex, with people's own subscriptions)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=__AGENTS_USER__
Group=__AGENTS_USER__
WorkingDirectory=__AGENTS_CODE__/runner
EnvironmentFile=__ENV_AGENTS__
Environment=MAV_AGENTS_DIR=__AGENTS_DATA__ HOME=__AGENTS_DATA__ PYTHONDONTWRITEBYTECODE=1
ExecStart=__AGENTS_CODE__/venv/bin/python __AGENTS_CODE__/runner/agent_runner.py
Restart=always
RestartSec=5
UMask=0077

# It holds sign-ins and Git tokens, and runs agents that run commands: it can
# write to its own folder and nothing else, and never becomes another account.
NoNewPrivileges=yes
CapabilityBoundingSet=
ProtectSystem=strict
ReadWritePaths=__AGENTS_DATA__
ProtectHome=yes
PrivateTmp=yes
LockPersonality=yes
RestrictRealtime=yes
# Not ProtectKernelTunables, ProtectProc or RestrictNamespaces: each one stops
# bubblewrap from making the box every agent runs in.
# RestrictSUIDSGID is also deliberately absent: bubblewrap needs setuid in its
# user namespace on some kernels (bwrap: Can't mkdir parents for /proc).
#
# Ubuntu 24.04 lets only programs with a profile make such a box: this one is
# for this service alone (installed by install.sh; ignored elsewhere).
AppArmorProfile=-mav-agent-runner

# A build that runs wild must not take the machine, nor this service, with it.
OOMPolicy=continue
TasksMax=2048
MemoryMax=75%
CPUWeight=50
IOWeight=50

[Install]
WantedBy=multi-user.target
