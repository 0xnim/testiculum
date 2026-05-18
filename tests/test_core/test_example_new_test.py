"""
Example: writing a new testiculum integration test.

Demonstrates:
- Using seeded harness fixtures
- Verifying paths via has_path
- Using topology fixtures directly
- Using the discovery-oriented seed pattern
"""

import pytest


class TestExampleNewTest:
    """Template for writing a new integration test with testiculum."""

    @pytest.mark.asyncio
    async def test_seeded_paths_two_nodes(self, harness_two_seeded):
        """Verify mutual path discovery after seeding."""
        alpha = harness_two_seeded["alpha"]
        beta = harness_two_seeded["beta"]

        # After seeding, each node knows a path to the other
        assert await beta.has_path(alpha.identity_hex), \
            "beta should know path to alpha"
        assert await alpha.has_path(beta.identity_hex), \
            "alpha should know path to beta"

    @pytest.mark.asyncio
    async def test_seeded_paths_three_nodes(self, harness_three_seeded):
        """Verify all paths in a three-node mesh after seeding."""
        nodes = harness_three_seeded
        for a in ["alpha", "beta", "gamma"]:
            for b in ["beta", "gamma", "alpha"]:
                if a == b:
                    continue
                has_p = await nodes[a].has_path(nodes[b].identity_hex)
                assert has_p, f"{a} should have path to {b}"

    @pytest.mark.asyncio
    async def test_node_identity_types(self, two_rnsd):
        """Verify identity and pub_key formats."""
        from testiculum.harness import NodeHarness
        harness = NodeHarness(two_rnsd)
        try:
            await harness.start_all()
            node = harness["alpha"]

            # Identity is a 16-byte truncated SHA-256 hash
            ident = node.identity_hex
            assert len(ident) == 32, f"expected 32 hex chars, got {len(ident)}"
            assert all(c in "0123456789abcdef" for c in ident), \
                "identity must be lowercase hex"

            # Public key is a 32-byte Ed25519 verifying key
            pk = node.pub_key
            assert len(pk) == 64, f"expected 64 hex chars, got {len(pk)}"
        finally:
            await harness.stop_all()

    @pytest.mark.asyncio
    async def test_announce_roundtrip(self, harness_two_seeded):
        """Announce returns valid dest_hash for use in external routing."""
        alpha = harness_two_seeded["alpha"]

        resp = await alpha.announce("my_app")
        assert resp.get("status") == "ok", f"announce failed: {resp}"

        dest_hash = alpha.dest_hash
        assert dest_hash is not None, "dest_hash must be set after announce"
        assert len(dest_hash) == 32, f"bad dest_hash length: {len(dest_hash)}"
