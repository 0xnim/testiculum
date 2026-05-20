import pytest
import asyncio
from testiculum.harness import NodeHarness

@pytest.mark.asyncio
async def test_tcp_link(rnsd_vs_binary_tcp):
    h = NodeHarness(rnsd_vs_binary_tcp)
    try:
        await h.start_all()
        await h.seed_all()
        dut = h["beta"]
        rnsd = h["alpha"]

        await dut.announce("tcp")
        await rnsd.announce("tcp")
        await asyncio.sleep(3)

        resp = await rnsd._daemon.initiate_link(
            dut.identity_hex,
            pub_key_hex=dut.full_pub_key,
            app_name="tcp",
        )
        print(f"link: {resp}", flush=True)
        assert resp.get("status") == "ok", f"link failed: {resp}"
        assert resp.get("link_active"), f"not active: {resp}"

        sresp = await rnsd._daemon.transport.send_recv(
            {"op": "send_over_link", "data_hex": "68656c6c6f"}
        )
        assert sresp.get("status") == "sent", f"send failed: {sresp}"

        await asyncio.sleep(2)
        msgs = await dut._daemon.recv_poll()
        print(f"recv: {msgs}", flush=True)
        assert len(msgs) > 0, f"no data: {msgs}"
    finally:
        await h.stop_all()
