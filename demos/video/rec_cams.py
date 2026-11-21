"""Record the top-down and the overview camera of ONE sim container, 5 fps, in segments of 20 min; the file name carries the start epoch.
Run inside the container (its ROS_DOMAIN_ID decides which robot): python3 rec_cams.py OUTDIR TAG ; stop: touch OUTDIR/TAG.stop"""
import sys, os, time, threading
import numpy as np, cv2, imageio, rclpy
from rclpy.node import Node
from sensor_msgs.msg import CompressedImage
D, TAG, FPS, SEG = sys.argv[1], sys.argv[2], 5, 1200
os.makedirs(D, exist_ok=True)
rclpy.init(); n = Node('cams_' + TAG); last = {}
def cb(k): return lambda m: last.__setitem__(k, cv2.imdecode(np.frombuffer(m.data, np.uint8), cv2.IMREAD_COLOR)[:, :, ::-1])
n.create_subscription(CompressedImage, '/sim/topdown/image_raw/compressed', cb('top'), 1)
n.create_subscription(CompressedImage, '/sim/overview/image_raw/compressed', cb('ov'), 1)
threading.Thread(target=lambda: rclpy.spin(n), daemon=True).start()
SZ = {'top': (768, 622), 'ov': (768, 432)}
while not os.path.exists(f'{D}/{TAG}.stop'):
    t0 = time.time(); ws = {k: imageio.get_writer(f'{D}/{TAG}_{k}_{int(t0)}.mp4', fps=FPS, codec='libx264', quality=7, macro_block_size=1) for k in SZ}
    k = 0
    while time.time() - t0 < SEG and not os.path.exists(f'{D}/{TAG}.stop'):
        for key in SZ:
            if key in last: ws[key].append_data(cv2.resize(np.ascontiguousarray(last[key]), SZ[key]))
        k += 1; time.sleep(max(0, t0 + k / FPS - time.time()))
    for w in ws.values(): w.close()
