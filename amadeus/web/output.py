"""Loopback-only persistent output control; frames use a separate local datagram channel."""

from amadeus.dmx.persistent import controller
from amadeus.rig.loader import load_rig_dict


def local(req):
    if req.client not in ("127.0.0.1", "::1"):
        raise ValueError("Persistent output control is available only on this computer")


def status(req):
    local(req)
    return controller.status()


def configure(req):
    local(req)
    body = req.body()
    if body.get("shutdown") is True:
        with controller.lock:
            if body.get("client") != controller.client or body.get("pid") != controller.pid:
                raise RuntimeError("This application does not own DMX output")
        controller.close()
        return controller.status()
    enabled = body.get("enabled")
    rig = load_rig_dict(req.show.load()) if enabled else None
    if enabled and not controller.enabled:
        from amadeus.dmx import usbshare

        usbshare.close_all()
    selection = req.show
    return controller.configure(enabled, rig, body.get("client"), body.get("pid"),
                                (getattr(selection, "set", None), getattr(selection, "rig", None)))


def acquire(req):
    local(req)
    body = req.body()
    result = controller.acquire(body.get("token"), body["rig"], body.get("pid"), body.get("ip"))
    from amadeus.web import rig

    rig.cancel_tests()
    return result


def release(req):
    local(req)
    body = req.body()
    controller.release(body.get("lease"), body.get("room"))
    return controller.status()


def room(req):
    local(req)
    body = req.body()
    return controller.control_room(body.get("token"), body.get("change"))


GET = {"/api/output": status}
POST = {"/api/output": configure, "/api/output/live": acquire,
        "/api/output/release": release, "/api/output/room": room}
