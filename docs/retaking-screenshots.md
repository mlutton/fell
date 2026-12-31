# Retaking the screenshots

The two pictures in the README come from sample mode: `docs/screenshots/now.png` (`/now`) and `docs/screenshots/ticket.png` (`/ticket/5012`). Retake them when those screens or the sample data change. You need Chromium, and a Python that has Flask.

## Before you start

- **Stop if the server's process is not alive after it starts.** Something else holds the port, and the capture would show that server, perhaps with real tickets. `kill -0` in the commands shows only that the process is alive, not that it holds the port: a server still starting while another program holds the port passes it. So check first that `ss -ltnH 'sport = :8477'` prints nothing.
- **Never use port 8430.** That is the port of the remote access example, where a Fell on your own data may be listening.
- **Open each image before committing** and see that it shows only the sample project. The commit hook checks that a picture holds pixel data only; no scan reads what it shows.

## The commands

Run them from the repository root. `PYTHON` names the Python to use when `python3` has no Flask. Chromium prints many `dbus` error lines here; the two lines that matter say `bytes written to file`.

```sh
scratch=$(mktemp -d)
mkdir -p docs/screenshots
env -i PATH="$PATH" HOME="$scratch" FELL_SOURCE=sample FELL_PORT=8477 "${PYTHON:-python3}" -B -s -m fell.shell.app serve >"$scratch/serve.log" 2>&1 &
pid=$!
sleep 2
if kill -0 "$pid"; then
    for page in now:now ticket:ticket/5012; do
        env -i PATH="$PATH" HOME="$scratch" timeout 60 chromium --headless --disable-gpu --hide-scrollbars \
            --force-device-scale-factor=1 --user-data-dir="$scratch/profile" --window-size=1240,1100 \
            --screenshot="docs/screenshots/${page%%:*}.png" "http://127.0.0.1:8477/${page#*:}"
    done
    kill "$pid"
    wait "$pid"
else
    cat "$scratch/serve.log"
    echo "no capture: the server did not start"
fi
"${PYTHON:-python3}" -c 'import shutil, sys; shutil.rmtree(sys.argv[1])' "$scratch"
```
