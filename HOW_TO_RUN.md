# EKS Dashboard kaise run karein

## Windows PowerShell par demo start karein

Is project mein `.venv` pehle se bana hua hai. PowerShell kholkar ye teen commands ek saath paste karein. Agar project kisi aur folder mein hai, pehli line mein uska path likhein.

```powershell
Set-Location "D:\Projects\EKS-dashboard\EKS-dashboard-Feb-2026"
$env:DASHBOARD_DEMO = "true"
.\.venv\Scripts\python.exe app.py
```

**PowerShell khula rakhein.** Jab `Application startup complete` dikhe, browser mein [http://127.0.0.1:8000/](http://127.0.0.1:8000/) kholein.

- **Demo data** aur **24 clusters** dikhne chahiye. AWS credentials, login ya Docker ki zaroorat nahi hai.
- Search mein `payments-prod` likhein. Cluster kholkar **Compute** aur **Resources** tabs dekhein.
- Server band karne ke liye PowerShell mein **Ctrl+C** dabayein. Dobara chalane ke liye upar wali teen commands repeat karein.

Demo ka data memory mein rehta hai. Restart par sample data reset ho jaata hai. Demo aapki existing database file ya AWS resources ko change nahi karta.

## Naye computer par pehli baar setup

Python 3.13 install karein. PowerShell mein us folder ko kholein jahan `app.py` aur `requirements.txt` hain. `python --version` se confirm karein ki Python 3.13.x chal raha hai. Phir ye commands run karein.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:DASHBOARD_DEMO = "true"
.\.venv\Scripts\python.exe app.py
```

Packages download karne ke liye internet chahiye. Har baar install karne ya virtual environment activate karne ki zaroorat nahi hai.

## Agar application start na ho

| Problem | Kya karein |
|---|---|
| `app.py` nahi mil raha | `Get-Location` se folder check karein. Project root mein `Test-Path .\app.py` ka result `True` aana chahiye. |
| `.venv\Scripts\python.exe` nahi mil raha | Upar diye gaye pehli baar setup ke steps follow karein. |
| `ModuleNotFoundError` | Project folder mein `.\.venv\Scripts\python.exe -m pip install -r requirements.txt` chalayein. |
| Login prompt ya 503 aa raha hai | Usi PowerShell window mein `$env:DASHBOARD_DEMO = "true"` set karke server dobara start karein. |
| Browser mein page nahi khul raha | Server wali window khuli rakhein. [Readiness check](http://127.0.0.1:8000/readyz) par `{"status":"ready"}` milna chahiye. |

**Agar port 8000 busy hai**, pehle check karein ki demo already chal raha hai ya nahi. Doosra server start karna ho toh project folder se ye commands chalayein.

```powershell
$env:DASHBOARD_DEMO = "true"
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8001 --ws wsproto
```

Ab [http://127.0.0.1:8001/](http://127.0.0.1:8001/) kholein.

## Real AWS data ya doosre platforms

Real AWS data ke liye pehle demo ko **Ctrl+C** se band karein. Nayi PowerShell window mein [AWS configuration guide](README.md#configuration-and-real-snapshots) follow karein. Shuruaat approved read-only account se karein. Manual refresh ke liye `SYNC_INTERVAL_SECONDS=0` aur upgrades band rakhne ke liye `ENABLE_UPGRADES=false` rakhein. Credentials Git mein commit na karein.

Linux, macOS aur Docker ke commands [README mein](README.md#run-the-offline-demo) hain.
