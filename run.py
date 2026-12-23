"""The entry point: `python run.py` starts the server on every network
interface, at port 8000 (HOST and PORT in app/config.py): this machine opens
http://127.0.0.1:8000, other devices on the network http://<this-machine-ip>:8000."""
import uvicorn

from app import config

if __name__ == "__main__":
    uvicorn.run("app.app:app", host=config.HOST, port=config.PORT, reload=False)
