# Cloud chat with the private laptop worker

Vercel and Render remain hosted. Supabase stores private case files, indexed passages,
conversations and feedback. A Python worker on the operator's laptop connects outward
to the Render service using TLS and a dedicated 64-lowercase-hex token. It does not
expose an inbound port, use a tunnel, receive database credentials, or log prompts.
The exact existing local model is used when installed (`jurischron-general:v3`).

## One-time setup (Windows PowerShell)
Run from your existing local project folder; don't switch or merge branches.

```powershell
cd "$HOME\OneDrive\Desktop\JurisChron_AI"
git fetch origin cloud-deployment
New-Item -ItemType Directory -Force "$HOME\JurisChron_Worker" | Out-Null
$worker = "$HOME\JurisChron_Worker\jurischron_ollama_worker.py"
git show origin/cloud-deployment:scripts/jurischron_ollama_worker.py | Set-Content -Encoding UTF8 $worker
$bytes = New-Object byte[] 32
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
$rng.GetBytes($bytes)
$rng.Dispose()
$workerToken = [BitConverter]::ToString($bytes).Replace('-','').ToLowerInvariant()
Set-Clipboard -Value $workerToken
```

In the existing Render service's **Environment**, add key `JC_OLLAMA_WORKER_TOKEN`
and paste the clipboard as its value, then Save and deploy. Do not send the
token in a chat, store it in source control, or expose it in screenshots.
The token does not provide database access, but authorizes the processing of
consented queued sample questions. Rotate it if exposed.

After deployment completes, ensure the local Ollama app is running, then:

```powershell
& ".\.venv312\Scripts\python.exe" "$HOME\JurisChron_Worker\jurischron_ollama_worker.py"
```

Paste the same token at the hidden prompt. If you still have it in the clipboard
you can paste it directly. Once the worker is connected, clear the clipboard
and remove the PowerShell variable in the setup shell. The worker can be stopped
with Ctrl+C. The cloud website and storage continue working when the laptop is off.

## Test
Sign into the cloud website, open AI Assistant, select an indexed sample case,
check the consent box and ask a question. Refresh the connection status if needed.
A queued turn is processed once by the worker, and a response with matching
source IDs is returned. If the model is offline or fails, the app returns
retrieved passages or an honest unavailable message. No automatic retraining.
General answers are unverified; only use sample documents. Quotas apply and
the free Render service may spin down or exhaust its monthly free instance hours.
