import re
VOCAB = [
  "autosar","classic autosar","adaptive autosar","some/ip","qnx","rtos","freertos","c++20","c++17","c/c++",
  "embedded","posix","spi","i2c","can","can-fd","ethernet","udp","tcp","uds","doip","diagnostics",
  "iso 26262","functional safety","aspice","misra","aurix","tc29x","mobileye","eyeq","simulink","model-based",
  "camera","adas","perception","hsm","bootloader","security","cryptography","preevision","davinci","tresos",
  "vectorcast","canoe","canalyzer","trace32","jenkins","github","python","typescript","matlab","qnx","embedded linux"
]
STOP = set(["and","or","the","with","for","to","of","in","on","at","as","from","by","a","an"])

def tokenize(text: str):
    return re.findall(r"[a-z0-9+#/.:-]{3,}", (text or "").lower())

def extract_keywords(resume_text: str):
    t = resume_text.lower()
    hits = [term for term in VOCAB if term in t]
    tokens = tokenize(t)
    for m in tokens:
        if m not in STOP and any(x in m for x in ["c++","/","-","aurix","eyeq","autosar","qnx","uds","spi","can","eth","simulink"]):
            hits.append(m)
    seen = set(); out = []
    for h in hits:
        if h not in seen:
            out.append(h); seen.add(h)
    return out[:30]
