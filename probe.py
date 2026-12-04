import time
from clevo_hw import Dchu

hw = Dchu()
print("DLL:", hw.path)
for i in range(3):
    t, raw = hw.telemetry()
    print(t)
    if i == 0:
        print("raw[0:40]:", raw[:40].hex(" "))
    time.sleep(1)
