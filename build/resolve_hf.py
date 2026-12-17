"""Resolve Hugging Face files to pinned revision, size and sha256. Usage: resolve_hf.py repo path [path...]"""
import json, sys, urllib.request

def resolve(repo, paths):
    rev = json.load(urllib.request.urlopen(f"https://huggingface.co/api/models/{repo}"))["sha"]
    body = json.dumps({"paths": paths}).encode()
    req = urllib.request.Request(f"https://huggingface.co/api/models/{repo}/paths-info/{rev}", body, {"Content-Type": "application/json"})
    return [{"url": f"https://huggingface.co/{repo}/resolve/{rev}/{f['path']}", "size": f["size"], "sha256": f["lfs"]["oid"]}
            for f in json.load(urllib.request.urlopen(req))]

if __name__ == "__main__":
    print(json.dumps(resolve(sys.argv[1], sys.argv[2:]), indent=1))
