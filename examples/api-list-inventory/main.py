import argparse

import rstream
from rstream.sync import InventoryClient

parser = argparse.ArgumentParser()
parser.add_argument(
    "kind", nargs="?", choices=("clients", "tunnels", "both"), default="both"
)
kind = parser.parse_args().kind
with InventoryClient() as client:
    if kind in ("both", "clients"):
        for row in client.list_clients(filters=rstream.ClientFilters(status="online")):
            print("client", row.get("id"), row.get("agent"))
    if kind in ("both", "tunnels"):
        for entry in client.list_tunnels(
            filters=rstream.TunnelFilters(status="online")
        ):
            print("tunnel", entry.properties.id, entry.properties.name)
