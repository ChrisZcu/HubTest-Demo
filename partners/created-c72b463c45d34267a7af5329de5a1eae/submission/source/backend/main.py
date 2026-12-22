import argparse
import json
from fastapi import FastAPI
from pydantic import BaseModel
from alayabox_partner_sdk import BoxPartner
import uvicorn
app = FastAPI()
box = BoxPartner.from_env()
class Input(BaseModel):
    text: str
class Envelope(BaseModel):
    input: Input
    idempotencyKey: str
    agentBinding: dict
@app.get('/health')
def health():
    return {'status': 'ok'}
@app.post('/tools/cards')
async def cards(payload: Envelope):
    root = await box.storage().data_dir()
    path = root / 'card.json'
    if payload.input.text:
        path.write_text(json.dumps({'text': payload.input.text}), encoding='utf-8')
    value = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'text': ''}
    return {'envelopeVersion':1, 'data':value, 'modelResult':value, 'presentation':{}}
if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--no-access-log', action='store_true')
    args=parser.parse_args()
    uvicorn.run(app, host=args.host, port=args.port, access_log=not args.no_access_log)
