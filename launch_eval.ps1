$proc = Start-Process -FilePath "c:\Users\HOME\Desktop\Fyp_NeuroTwinAI-Lite\.venv\Scripts\python.exe" -ArgumentList "-u", "backend\scripts\run_xai_eval_v3.py" -WorkingDirectory "c:\Users\HOME\Desktop\Fyp_NeuroTwinAI-Lite" -RedirectStandardOutput "logs\xai_eval_v3_resume.log" -RedirectStandardError "logs\xai_eval_v3_resume_err.log" -PassThru
Write-Output "PID: $($proc.Id)"
