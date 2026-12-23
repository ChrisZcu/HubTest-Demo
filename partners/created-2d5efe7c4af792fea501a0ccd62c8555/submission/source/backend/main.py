import argparse
from fastapi import FastAPI
import uvicorn

app = FastAPI()

@app.get("/greeting")
def greeting():
    return {"message": "来自 AlayaHub 的问候", "version": "1.0.51"}

@app.get("/health")
def health():
    return {"status": "ok"}

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--no-access-log", action="store_true")
    args = parser.parse_args()
    uvicorn.run(app, host=args.host, port=args.port, access_log=not args.no_access_log)
