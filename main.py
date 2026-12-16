"""Run the Telegram bot and the web inbox in one hosting process."""

import os

import uvicorn

from bot import dp, make_bot
from dashboard import create_app


app = create_app(make_bot(), dp)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
