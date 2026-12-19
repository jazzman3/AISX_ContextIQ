import signal,threading,logging
from .config import Settings
from .db import DB
from .engine import Engine
def main():
    logging.basicConfig(level=logging.INFO);s=Settings.from_env();db=DB(s.db);db.init();event=threading.Event()
    for sig in (signal.SIGINT,signal.SIGTERM):signal.signal(sig,lambda *_:event.set())
    Engine(db,s).serve(event)
if __name__=="__main__":main()
