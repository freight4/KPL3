from fastapi import WebSocket
from typing import List

class ConnectionManager:

    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)
        print(f"🟢 New WebSocket connection. Total: {len(self.active_connections)}")
    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: dict):
        print(f"📡 Broadcasting message to {len(self.active_connections)} connections")
        print(f"📨 Message: {message}")

        for connection in self.active_connections.copy():
            try:
                await connection.send_json(message)
                print("✅ Message successfully sent to a connection")

            except Exception as e:
                print(f"❌ Failed to send message: {e}")
                self.disconnect(connection)


manager = ConnectionManager()