#!/usr/bin/env bash
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
    echo "Setting up for the first time..."
    python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt
fi
if [ ! -f .env ]; then
    echo "Missing .env file. Copy .env.example to .env and paste the bot token in it."
    exit 1
fi

while true; do
    [ -f data/rollback.py ] && .venv/bin/python data/rollback.py
    .venv/bin/python bot.py
    code=$?
    # 1 = crashed, 3 = keeps crashing, 4 = updated, anything else = stopped on purpose
    if [ $code -eq 4 ]; then
        continue
    elif [ $code -eq 3 ]; then
        echo "The bot keeps crashing, trying again in 5 minutes. Ctrl+C to stop it."
        sleep 300
    elif [ $code -eq 1 ]; then
        echo "The bot stopped, restarting in 10 seconds. Ctrl+C to stop it."
        sleep 10
    else
        break
    fi
done
