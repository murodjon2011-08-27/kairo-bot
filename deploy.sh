#!/usr/bin/env bash
# Kairo AI botni terminaldan Render.com ga joylash (bir marta ishga tushiriladi).
# app.py, requirements.txt va .env shu skript bilan bitta papkada bo'lsin.
set -euo pipefail
cd "$(dirname "$0")"

SERVICE_NAME="${SERVICE_NAME:-kairo-ai-bot}"

for cmd in git gh render; do
  command -v "$cmd" >/dev/null || { echo "❌ '$cmd' o'rnatilmagan"; exit 1; }
done
for file in app.py requirements.txt .env; do
  [ -f "$file" ] || { echo "❌ $file topilmadi"; exit 1; }
done

# .env dan qiymat o'qish
env_get() {
  { grep -E "^$1=" .env || true; } | tail -n1 | cut -d= -f2- | tr -d "\r\"'"
}

BOT_TOKEN="$(env_get BOT_TOKEN)"
GROQ_API_KEY="$(env_get GROQ_API_KEY)"
ADMIN_ID="$(env_get ADMIN_ID)"
DAILY_LIMIT="$(env_get DAILY_LIMIT)"
[ -n "$BOT_TOKEN" ] && [ -n "$GROQ_API_KEY" ] || { echo "❌ .env da BOT_TOKEN va GROQ_API_KEY bo'lishi shart"; exit 1; }

# Maxfiy fayllar GitHub ga chiqib ketmasin
touch .gitignore
for item in .env '*.db' __pycache__/; do
  grep -qxF -- "$item" .gitignore || printf '\n%s\n' "$item" >> .gitignore
done

[ -d .git ] || git init
if git ls-files --error-unmatch .env >/dev/null 2>&1; then
  echo "❌ .env git ga qo'shilgan. Avval: git rm --cached .env (kalitlarni ham yangilang)"; exit 1
fi
git add app.py requirements.txt .gitignore deploy.sh
git diff --cached --quiet || git commit -m "Kairo AI bot"
git branch -M main

# GitHub
gh auth status >/dev/null 2>&1 || gh auth login
if git remote get-url origin >/dev/null 2>&1; then
  git push -u origin main
else
  gh repo create "$SERVICE_NAME" --private --source=. --remote=origin --push
fi
REPO_URL="$(gh repo view --json url -q .url)"

# Render
render login
render workspace set
render services create \
  --name "$SERVICE_NAME" \
  --type web_service \
  --runtime python \
  --plan free \
  --region frankfurt \
  --repo "$REPO_URL" \
  --branch main \
  --build-command "pip install -r requirements.txt" \
  --start-command "python app.py" \
  --env-var "BOT_TOKEN=$BOT_TOKEN" \
  --env-var "GROQ_API_KEY=$GROQ_API_KEY" \
  --env-var "ADMIN_ID=${ADMIN_ID:-2073047533,6422507739,7710463922}" \
  --env-var "DAILY_LIMIT=${DAILY_LIMIT:-20}" \
  --env-var "DB_FILE=kairo_bot.db" \
  --env-var "PYTHON_VERSION=3.12.8" \
  --confirm \
  --output text

echo "✅ Tayyor. Holatni https://dashboard.render.com da tekshiring."