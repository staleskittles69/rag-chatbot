"""Start the local RAG chatbot: python run.py"""
import os

from app import create_app

app = create_app()

if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    # threaded=True keeps the UI responsive while a model is generating.
    # The reloader is disabled so only one background processing worker runs.
    app.run(host=host, port=port, debug=False, use_reloader=False, threaded=True)
