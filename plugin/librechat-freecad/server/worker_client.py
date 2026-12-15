"""Send declarative model requests to the local FreeCAD worker."""

import asyncio
import json



MAX_WIRE_BYTES = 32768


async def submit_model(socket_path, payload, *, reply_limit=MAX_WIRE_BYTES):
    try:
        data = json.dumps(payload, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except (ValueError, OverflowError):
        return {"status": "invalid", "message": "Les cotes doivent être des nombres finis."}
    if len(data) > MAX_WIRE_BYTES:
        return {"status": "invalid", "message": "Demande trop longue."}


    async def exchange():
        reader, writer = await asyncio.open_unix_connection(socket_path, limit=reply_limit)
        try:
            writer.write(data + b"\n")
            await writer.drain()
            line = await reader.readline()
            if not line.endswith(b"\n"):
                raise ValueError("Incomplete worker reply")
            result = json.loads(line)
            if not isinstance(result, dict):
                raise ValueError("Invalid worker reply")
            return result
        finally:
            writer.close()

    try:
        return await asyncio.wait_for(exchange(), timeout=30)
    except TimeoutError:
        return {"status": "unavailable", "message": "Le worker FreeCAD n’a pas répondu à temps."}
    except (OSError, ValueError, NotImplementedError):
        return {"status": "unavailable", "message": "Le worker FreeCAD local ne répond pas."}
