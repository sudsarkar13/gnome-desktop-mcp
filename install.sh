#!/bin/sh
set -e

src=$(cd "$(dirname "$0")" && pwd)
app="$HOME/.local/share/claude-computer-use"
extension="$HOME/.local/share/gnome-shell/extensions/computer-use@local"
applications="$HOME/.local/share/applications"

mkdir -p "$app" "$extension" "$applications"
cp "$src/server.py" "$app/"
rm -f "$app/card.html"  # from version 0.9.0
cp "$src"/extension/* "$extension/"
sed "s|@SERVER@|$app/server.py|" "$src/computer-use-revoke.desktop.in" \
    > "$applications/computer-use-revoke.desktop"

/usr/bin/python3 - <<'EOF'
from gi.repository import Gio

settings = Gio.Settings(schema_id="org.gnome.shell")
enabled = settings.get_strv("enabled-extensions")
if "computer-use@local" not in enabled:
    settings.set_strv("enabled-extensions", enabled + ["computer-use@local"])
    Gio.Settings.sync()
EOF

if command -v claude >/dev/null; then
    claude mcp add --scope user linux-desktop -- /usr/bin/python3 "$app/server.py" ||
        echo "linux-desktop is already registered with Claude Code."
else
    echo "Claude Code not found. Register $app/server.py with your MCP client."
fi

echo "Installed. Log out and back in to load the cursor extension."
