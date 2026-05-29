@echo off
echo ================================
echo  智慧防詐系統 - 一鍵安裝啟動
echo ================================
echo.

echo [1/2] 安裝必要套件...
pip install fastapi uvicorn pydantic

echo.
echo [2/2] 啟動防詐系統...
echo.
echo  API 文件：http://localhost:8000/docs
echo  監控儀表板：http://localhost:8000/dashboard
echo.
python app.py
