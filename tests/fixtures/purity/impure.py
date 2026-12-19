import datetime
import time

counter = 0


def stampNow(d, c):
    global counter
    counter += 1
    print(datetime.datetime.now())
    return {**d, "stamp": int(time.time() * 1000)}
