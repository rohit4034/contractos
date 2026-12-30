"""Load bind-mounted secret env file (Dokploy cannot see host env_file paths)."""
import os
path = "/run/secrets/contractos.env"
if os.path.exists(path):
    for line in open(path):
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.strip().split("=", 1)
            os.environ.setdefault(k, v.strip("\"'"))
    print("loaded secret keys:", sorted(
        l.split("=")[0] for l in open(path) if "=" in l))
os.execvp("contractos", ["contractos", "--db", os.environ.get("CONTRACTOS_DB", "/data/contractos.db"),
                         "serve", "--port", "8080"])
