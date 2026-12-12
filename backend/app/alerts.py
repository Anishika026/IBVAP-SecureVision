"""
Command & Response notification layer.

- WebSocketManager broadcasts real-time events/incidents to every connected
  dashboard client.
- send_email / send_sms are thin, swappable stubs: wire them to SES/SMTP or
  Twilio/SNS in production. They are deliberately isolated behind one
  function each so ops can enable/disable a channel with one line.
"""
import json
import logging
import os
from typing import Any, Dict, List

from fastapi import WebSocket

logger = logging.getLogger("ibvap.alerts")

EMAIL_ENABLED = os.getenv("IBVAP_EMAIL_ALERTS", "false").lower() == "true"
SMS_ENABLED = os.getenv("IBVAP_SMS_ALERTS", "false").lower() == "true"
ALERT_EMAIL_TO = os.getenv("IBVAP_ALERT_EMAIL", "soc@example.gov")


class WebSocketManager:
    def __init__(self) -> None:
        self.active: List[WebSocket] = []

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.active.append(ws)
        logger.info("Dashboard client connected (%d active)", len(self.active))

    def disconnect(self, ws: WebSocket) -> None:
        if ws in self.active:
            self.active.remove(ws)
        logger.info("Dashboard client disconnected (%d active)", len(self.active))

    async def broadcast(self, message: Dict[str, Any]) -> None:
        payload = json.dumps(message, default=str)
        stale = []
        for ws in self.active:
            try:
                await ws.send_text(payload)
            except Exception:
                stale.append(ws)
        for ws in stale:
            self.disconnect(ws)


ws_manager = WebSocketManager()


def send_email(subject: str, body: str) -> bool:
    if not EMAIL_ENABLED:
        logger.debug("Email alerts disabled; would have sent: %s", subject)
        return False
    # Plug in SMTP/SES here.
    logger.info("EMAIL -> %s: %s", ALERT_EMAIL_TO, subject)
    return True


def send_sms(body: str) -> bool:
    if not SMS_ENABLED:
        logger.debug("SMS alerts disabled; would have sent: %s", body)
        return False
    # Plug in Twilio/SNS here.
    logger.info("SMS -> on-call roster: %s", body)
    return True
