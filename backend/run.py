import os
from dotenv import load_dotenv
load_dotenv()
from app import create_app,start_discovery_responder
app=create_app()
if __name__=="__main__":
    start_discovery_responder(int(os.getenv("DISCOVERY_PORT","4210")))
    app.run(host=os.getenv("HOST","0.0.0.0"),port=int(os.getenv("PORT","8000")),debug=os.getenv("DEBUG","false").lower()=="true",use_reloader=False)
