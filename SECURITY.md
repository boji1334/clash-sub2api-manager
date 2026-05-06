# Security Policy

This application can read and change Clash/Mihomo routing state. Treat it as an operations console.

## Recommendations

- Set `MANAGER_TOKEN` before exposing the app outside localhost.
- Keep the Clash/Mihomo External Controller bound to `127.0.0.1`.
- Do not commit `.env`, uploaded configs, generated backups, logs, or runtime data.
- Rotate `CLASH_SECRET` and `MANAGER_TOKEN` if they are accidentally exposed.
- Put the service behind HTTPS or an SSH tunnel for public deployments.

## Reporting Issues

Please report security issues privately to the project maintainer rather than opening a public issue with secrets or live server details.
