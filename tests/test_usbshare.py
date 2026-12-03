import os

import pytest

from amadeus.dmx import outputs, usbshare

USB_RIG = {"output": {"type": "enttec_open", "port": "auto"}, "fixtures": [{"universe": 1}]}
NET_RIG = {"output": {"type": "artnet"}, "fixtures": [{"universe": 1}]}


class FakeOut:
    opened: list = []

    def __init__(self):
        self.closed = False
        self.sent = []
        FakeOut.opened.append(self)

    def send(self, u):
        self.sent.append(u)

    def blackout(self, u):
        self.sent.append(("off", list(u)))

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    FakeOut.opened = []
    monkeypatch.setattr(usbshare, "CLAIM_FILE", tmp_path / "usb-claim")
    monkeypatch.setattr(outputs, "open_output", lambda rig, ip=None, owner=False: FakeOut())
    usbshare.close_all()
    yield
    usbshare.close_all()


def test_the_kept_output_is_opened_once_and_not_closed_by_its_users():
    usbshare.keep(USB_RIG)
    a, b = usbshare.lease(USB_RIG), usbshare.lease(USB_RIG)
    a.send({1: b"x"})
    a.close()
    b.close()
    assert len(FakeOut.opened) == 1 and not FakeOut.opened[0].closed
    assert FakeOut.opened[0].sent == [{1: b"x"}]


def test_a_changed_or_removed_output_closes_the_kept_one():
    usbshare.keep(USB_RIG)
    usbshare.keep({"output": {"type": "enttec_pro", "port": "COM9"}, "fixtures": []})
    assert FakeOut.opened[0].closed and len(FakeOut.opened) == 2
    usbshare.keep(NET_RIG)
    assert FakeOut.opened[1].closed


def test_identify_goes_one_by_one_in_address_order_then_all_together():
    from amadeus.web.rig import identify_steps

    rig = {
        "fixtures": [
            {"id": "c", "universe": 1, "address": 40},
            {"id": "a", "universe": 1, "address": 1},
            {"id": "u", "universe": 1},
            {"id": "b", "universe": 1, "address": 20},
        ]
    }
    steps = identify_steps(rig, ["c", "a", "u", "b"])
    assert steps == [({"a"}, 1.0), ({"b"}, 1.0), ({"c"}, 1.0), ({"u"}, 1.0), ({"a", "b", "c", "u"}, 2.0)]
    assert identify_steps(rig, ["b"]) == [({"b"}, 2.0)]


def test_a_network_output_is_not_kept():
    usbshare.keep(NET_RIG)
    assert FakeOut.opened == []
    out = usbshare.lease(NET_RIG)
    out.close()
    assert FakeOut.opened[0].closed


def test_a_show_claims_the_interface_and_the_server_takes_it_back(monkeypatch):
    usbshare.keep(USB_RIG)
    other = os.getpid() + 1
    monkeypatch.setattr(usbshare, "_alive", lambda pid: True)
    usbshare.CLAIM_FILE.write_text(str(other))
    assert usbshare.claimed_by_other()
    with usbshare._lock:
        usbshare._drop()
    with pytest.raises(RuntimeError, match="a show has it"):
        usbshare.lease(USB_RIG)
    monkeypatch.setattr(usbshare, "_alive", lambda pid: False)  # the show ended
    assert usbshare.lease(USB_RIG) is not None
    assert len(FakeOut.opened) == 2
