import csv
import json
import math
import os
import time

import cv2
import numpy as np

CAMERA_INDEX = 'rtsp://root:root@169.254.180.199/axis-media/media.amp'
TARGET_FPS = 45
OSC_IP = "127.0.0.1"
OSC_PORT = 57120

CALIBRATION_FILE = "calibration.json"

class PositionRecorder:

    def __init__(self, filename="tracking_log.csv"):
        self.filename = filename
        self.file = open(self.filename, 'w', newline='')
        self.writer = csv.writer(self.file)
        self.writer.writerow([
            "timestamp", "test_type", "target_info", 
            "raw_x", "raw_y", "filt_x", "filt_y", 
            "raw_err", "filt_err"
        ])

        self.is_recording = False
        self.test_type: str | None = None
        self.target_x = 0.0
        self.target_y = 0.0
        self.line_p1 = (0.0, 0.0)
        self.line_p2 = (0.0, 0.0)
        self.start_time = 0.0
        self.duration = 0.0
        self.raw_errors: list[float] = []
        self.filt_errors: list[float] = []

    def start_point_test(self, target_x: float, target_y: float, duration: float = 10.0):
        self.test_type = "point"
        self.target_x = target_x
        self.target_y = target_y
        self.duration = duration
        self.start_time = time.time()
        self.is_recording = True
        self.raw_errors.clear()
        self.filt_errors.clear()
        print(f"\n[recorder] Started {self.duration}s POINT test for target ({target_x}, {target_y}). Hold still!")

    def start_line_test(self, x1: float, y1: float, x2: float, y2: float):
        self.test_type = "line"
        self.line_p1 = (x1, y1)
        self.line_p2 = (x2, y2)
        self.start_time = time.time()
        self.is_recording = True
        self.raw_errors.clear()
        self.filt_errors.clear()
        print(f"\n[recorder] Started LINE test from ({x1}, {y1}) to ({x2}, {y2}).")
        print("[recorder] Walk the line. Press 'L' again to stop recording.")

    def _calc_line_error(self, px: float, py: float) -> float:
        x1, y1 = self.line_p1
        x2, y2 = self.line_p2
        num = abs((y2 - y1) * px - (x2 - x1) * py + x2 * y1 - y2 * x1)
        den = math.hypot(y2 - y1, x2 - x1)
        return num / den if den != 0 else 0.0

    def update(self, timestamp: float, raw_pos: tuple[float, float] | None, filt_pos: tuple[float, float]):
        if not self.is_recording:
            return

        raw_x = raw_pos[0] if raw_pos else None
        raw_y = raw_pos[1] if raw_pos else None
        filt_x, filt_y = filt_pos

        raw_err = None

        if self.test_type == "point":
            target_info = f"{self.target_x},{self.target_y}"
            if raw_x is not None and raw_y is not None:
                raw_err = math.hypot(raw_x - self.target_x, raw_y - self.target_y)
                self.raw_errors.append(raw_err)

            filt_err = math.hypot(filt_x - self.target_x, filt_y - self.target_y)
            self.filt_errors.append(filt_err)

            if timestamp - self.start_time >= self.duration:
                self.finish_test()

        elif self.test_type == "line":
            target_info = f"{self.line_p1[0]},{self.line_p1[1]};{self.line_p2[0]},{self.line_p2[1]}"
            if raw_x is not None and raw_y is not None:
                raw_err = self._calc_line_error(raw_x, raw_y)
                self.raw_errors.append(raw_err)

            filt_err = self._calc_line_error(filt_x, filt_y)
            self.filt_errors.append(filt_err)

        self.writer.writerow([
            timestamp, self.test_type, target_info, 
            raw_x, raw_y, filt_x, filt_y, 
            raw_err, filt_err
        ])

    def finish_test(self):
        self.is_recording = False
        label = self.test_type.upper() if self.test_type else "UNKNOWN"
        print(f"\n[recorder] {label} Test finished!")

        if not self.raw_errors:
            print("[recorder] No raw data collected during this test!")
            return

        raw_mean = np.mean(self.raw_errors)

        if self.test_type == "point":
            print(f"=== JITTER RESULTS FOR TARGET ({self.target_x}, {self.target_y}) ===")
        elif self.test_type == "line":
            print(f"=== ACCURACY RESULTS FOR LINE ({self.line_p1}) to ({self.line_p2}) ===")

        print(f"Raw  Error: {raw_mean:.4f} norm units ({raw_mean * 100:.2f}%)")
        print("==================================================")

    def close(self):
        if self.is_recording:
            self.finish_test()
        self.file.close()
        print(f"[recorder] Log saved to {self.filename}")

def detect_blob(gray, threshold=235, min_area=50, roi_mask=None,
                close_kernel=None):
    _, mask = cv2.threshold(gray, threshold, 255, cv2.THRESH_BINARY)

    if roi_mask is not None:
        mask = cv2.bitwise_and(mask, roi_mask)

    if close_kernel is not None:
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, close_kernel)

    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL,
                                   cv2.CHAIN_APPROX_SIMPLE)

    if not contours:
        return None

    largest = max(contours, key=cv2.contourArea)
    area = cv2.contourArea(largest)

    if area < min_area:
        return None

    M = cv2.moments(largest)
    if M["m00"] == 0:
        return None

    cx = M["m10"] / M["m00"]
    cy = M["m01"] / M["m00"]
    return cx, cy, area, mask

def setup_roi(camera_index=0):
    cap = cv2.VideoCapture(camera_index)
    if not cap.isOpened():
        print("[roi] ERROR: cannot open camera", camera_index)
        return None

    print("=== ROI SETUP ===")
    print("Draw a rectangle around the performance area.")
    print("Press SPACE or ENTER to confirm, ESC to cancel.\n")

    ret, frame = cap.read()
    cap.release()

    if not ret:
        print("[roi] ERROR: cannot read frame.")
        return None

    roi = cv2.selectROI("Select ROI", frame, fromCenter=False,
                        showCrosshair=True)
    cv2.destroyAllWindows()

    if roi == (0, 0, 0, 0):
        print("[roi] Cancelled.")
        return None

    x, y, w, h = roi
    print(f"[roi] Selected: x={x}, y={y}, w={w}, h={h}")

    data = {}
    if os.path.exists(CALIBRATION_FILE):
        with open(CALIBRATION_FILE, "r") as f:
            data = json.load(f)

    data["roi"] = {"x": int(x), "y": int(y), "w": int(w), "h": int(h)}
    with open(CALIBRATION_FILE, "w") as f:
        json.dump(data, f, indent=2)

    print(f"[roi] Saved to {CALIBRATION_FILE}")
    return (x, y, w, h)

def build_roi_mask(roi, frame_shape):
    mask = np.zeros(frame_shape[:2], dtype=np.uint8)
    x, y, w, h = roi["x"], roi["y"], roi["w"], roi["h"]
    mask[y:y+h, x:x+w] = 255
    return mask

def run_calibration(camera_index=0, threshold=200):
    cap = cv2.VideoCapture(camera_index)
    if not cap.isOpened():
        print("[calibration] ERROR: cannot open camera", camera_index)
        return None

    pixel_points = []
    room_points = []

    print("=== CALIBRATION MODE ===")
    print("Place the IR LED at a known room position (at performance height).")
    print("Press SPACE to capture the blob position.")
    print("Press Q when done (need >= 4 points).")
    print("Press ESC to abort.\n")

    while True:
        ret, frame = cap.read()
        if not ret:
            break

        display = frame.copy()
        blob = detect_blob(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), threshold)

        if blob is not None:
            cx, cy, area, _ = blob
            cv2.circle(display, (int(cx), int(cy)), 8, (0, 255, 0), 2)
            cv2.putText(display, f"({int(cx)}, {int(cy)})",
                        (int(cx) + 12, int(cy) - 12),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)

        cv2.putText(display,
                    f"Points: {len(pixel_points)}/4+  |  SPACE=capture  Q=done",
                    (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)

        cv2.imshow("Calibration", display)
        key = cv2.waitKey(1) & 0xFF

        if key == 27:
            print("[calibration] Aborted.")
            cap.release()
            cv2.destroyAllWindows()
            return None

        if key == ord(' '):
            if blob is None:
                print("  No blob detected -- move the LED into view.")
                continue
            cx, cy, _ = blob
            try:
                coords = input(f"  Blob at pixel ({cx:.0f}, {cy:.0f}). "
                               f"Enter room x y (metres, space-separated): ")
                rx, ry = map(float, coords.split())
            except (ValueError, EOFError):
                print("  Invalid input, try again.")
                continue

            pixel_points.append([cx, cy])
            room_points.append([rx, ry])
            print(f"  Saved point {len(pixel_points)}: "
                  f"pixel ({cx:.0f},{cy:.0f}) -> room ({rx},{ry})")

        if key == ord('q') or key == ord('Q'):
            if len(pixel_points) < 4:
                print(f"  Need at least 4 points, have {len(pixel_points)}.")
                continue
            break

    cap.release()
    cv2.destroyAllWindows()

    src = np.array(pixel_points, dtype=np.float32)
    dst = np.array(room_points, dtype=np.float32)
    H, status = cv2.findHomography(src, dst)

    if H is None:
        print("[calibration] ERROR: homography computation failed.")
        return None

    try:
        R = float(input("Enter room radius in metres: "))
    except (ValueError, EOFError):
        R = 1.0
        print(f"  Invalid input, defaulting to R={R}")

    data = {}
    if os.path.exists(CALIBRATION_FILE):
        with open(CALIBRATION_FILE, "r") as f:
            data = json.load(f)

    data.update({
        "homography": H.tolist(),
        "room_radius": R,
        "pixel_points": pixel_points,
        "room_points": room_points,
    })
    with open(CALIBRATION_FILE, "w") as f:
        json.dump(data, f, indent=2)

    print(f"[calibration] Saved to {CALIBRATION_FILE}")
    return data

def load_calibration():
    if not os.path.exists(CALIBRATION_FILE):
        return None
    with open(CALIBRATION_FILE, "r") as f:
        data = json.load(f)
    data["homography"] = np.array(data["homography"], dtype=np.float64)
    return data

def pixel_to_room(u, v, H, room_radius):
    pt = np.array([[[u, v]]], dtype=np.float32)
    mapped = cv2.perspectiveTransform(pt, H)
    x_room = mapped[0][0][0]
    y_room = mapped[0][0][1]

    x_norm = x_room / room_radius
    y_norm = y_room / room_radius

    r = np.sqrt(x_norm**2 + y_norm**2)
    if r > 1.0:
        x_norm /= r
        y_norm /= r

    return float(x_norm), float(y_norm)

def compute_room_boundary_pixels(H_inv, room_radius, n_points=72):
    angles = np.linspace(0, 2 * np.pi, n_points, endpoint=False)
    room_pts = np.array([[[room_radius * np.cos(a),
                           room_radius * np.sin(a)]]
                         for a in angles], dtype=np.float32)
    pixel_pts = cv2.perspectiveTransform(room_pts, H_inv)
    return pixel_pts.reshape(-1, 1, 2).astype(np.int32)

def draw_room_boundary(display, boundary_pixels, color=(255, 255, 0)):
    cv2.polylines(display, [boundary_pixels], isClosed=True, color=color,
                  thickness=2)

def make_osc_client(ip=OSC_IP, port=OSC_PORT):
    from pythonosc import udp_client
    return udp_client.SimpleUDPClient(ip, port)

def send_position(client, x, y, z=0.0):
    client.send_message("/source/position/xyz", [float(x), float(y), float(z)])

from collections import deque

class MovingAverageFilter:

    def __init__(self, window_size: int = 3):
        self.window_size = window_size
        self.history = deque(maxlen=window_size)

    def update(self, pos: tuple[float, float] | None) -> tuple[float, float] | None:
        if pos is None:
            return None

        self.history.append(pos)
        avg_x = sum(p[0] for p in self.history) / len(self.history)
        avg_y = sum(p[1] for p in self.history) / len(self.history)

        return float(avg_x), float(avg_y)

    def clear(self):
        self.history.clear()

class HoldAndWait:

    def __init__(self, alpha: float = 0.2):
        self.alpha = alpha
        self.x = 0.0
        self.y = 0.0
        self.initialized = False 
        self.last_time = None

    def update(self, measurement: tuple[float, float] | None, timestamp: float) -> tuple[float, float]:
        if not self.initialized:
            if measurement is not None:
                self.x, self.y = measurement
                self.initialized = True
            return self.x, self.y

        if measurement is not None:
            mx, my = measurement
            self.x = (1 - self.alpha) * self.x + self.alpha * mx
            self.y = (1 - self.alpha) * self.y + self.alpha * my

        return self.x, self.y

def draw_debug_overlay(frame, gray, blob, roi_mask, roi_rect, boundary_pixels,
                       x, y, measurement, filt_initialized, H_inv, R, use_ma,
                       target_fps, current_fps, recorder, now):

    draw_room_boundary(frame, boundary_pixels)

    if roi_rect is not None:
        rx, ry = roi_rect["x"], roi_rect["y"]
        rw, rh = roi_rect["w"], roi_rect["h"]
        cv2.rectangle(frame, (rx, ry), (rx + rw, ry + rh),
                      (128, 128, 128), 1)

    if roi_mask is not None:
        gray_roi = cv2.bitwise_and(gray, roi_mask)
    else:
        gray_roi = gray
    _, max_val, _, max_loc = cv2.minMaxLoc(gray_roi)
    cv2.drawMarker(frame, max_loc, (255, 255, 255),
                   cv2.MARKER_DIAMOND, 12, 1)
    cv2.putText(frame, f"{int(max_val)}",
                (max_loc[0] + 10, max_loc[1] - 10),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)

    if blob is not None:
        bx, by, _, _ = blob
        cv2.circle(frame, (int(bx), int(by)), 8, (0, 255, 0), 2)

    if filt_initialized:
        room_pt = np.array([[[x * R, y * R]]], dtype=np.float32)
        ghost_px = cv2.perspectiveTransform(room_pt, H_inv)
        gx, gy = int(ghost_px[0][0][0]), int(ghost_px[0][0][1])
        cv2.circle(frame, (gx, gy), 10, (0, 165, 255), 1)
        cv2.drawMarker(frame, (gx, gy), (0, 165, 255),
                       cv2.MARKER_CROSS, 8, 1)

    status = "TRACKING" if measurement is not None else "PREDICTING"
    ma_status = " [MA: ON]" if use_ma else " [MA: OFF]"
    cv2.putText(frame,
                f"{status}  pos=({x:.2f}, {y:.2f})  bright={int(max_val)}{ma_status}",
                (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.6,
                (0, 255, 0) if measurement else (0, 0, 255), 1)

    if recorder:
        if recorder.is_recording:
            if recorder.test_type == "point":
                elapsed = now - recorder.start_time
                remain = max(0.0, recorder.duration - elapsed)
                cv2.putText(frame, f"POINT TEST: {remain:.1f}s left. Target: ({recorder.target_x}, {recorder.target_y})", 
                            (10, 75), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
            elif recorder.test_type == "line":
                cv2.putText(frame, f"LINE TEST: ({recorder.line_p1[0]},{recorder.line_p1[1]}) -> ({recorder.line_p2[0]},{recorder.line_p2[1]}). Press L to stop.", 
                            (10, 75), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
        else:
            cv2.putText(frame, "Press SPACE for Point Test, L for Line Test", 
                        (10, 75), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 1)

    cv2.putText(frame, f"FPS: {current_fps}", (10, 50),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6,
                (0, 255, 0) if current_fps >= target_fps else (0, 0, 255), 1)

def handle_keyboard_events(key, use_ma, recorder, cap):
    if key == ord('q'):
        return True, use_ma

    if key == ord('m') or key == ord('M'):
        use_ma = not use_ma
        print(f"[tracker] Moving Average Filter: {'ON' if use_ma else 'OFF'}")

    if key == ord(' ') and recorder and not recorder.is_recording:
        try:
            coords = input(f"\n[recorder] Enter known target X Y (space-separated): ")
            tx, ty = map(float, coords.split())
            recorder.start_point_test(tx, ty, 10.0)
        except Exception as e:
            print(f"[recorder] Invalid input, test cancelled. ({e})")

    if (key == ord('l') or key == ord('L')) and recorder:
        if not recorder.is_recording:
            try:
                coords = input(f"\n[recorder] Enter line coords X1 Y1 X2 Y2 (space-separated): ")
                x1, y1, x2, y2 = map(float, coords.split())
                recorder.start_line_test(x1, y1, x2, y2)
            except Exception as e:
                print(f"[recorder] Invalid input, test cancelled. ({e})")
        elif recorder.test_type == "line":
            recorder.finish_test()

    if key == ord('s') or key == ord('S'):
        cap.set(cv2.CAP_PROP_SETTINGS, 1)

    return False, use_ma

def run_tracker(threshold=200, use_gui=False, record_path=None, fps=TARGET_FPS,
                osc_ip=OSC_IP, osc_port=OSC_PORT, debug_vision=False,
                limit_fps=False):
    cal = load_calibration()
    if cal is None:
        print("[tracker] No calibration found. Run with --calibrate first.")
        return

    H = cal["homography"]
    R = cal["room_radius"]

    H_inv = np.linalg.inv(H)
    boundary_pixels = compute_room_boundary_pixels(H_inv, R)

    roi_mask = None
    roi_rect = cal.get("roi")
    if roi_rect is not None:
        cap_tmp = cv2.VideoCapture(CAMERA_INDEX)
        ret, tmp = cap_tmp.read()
        cap_tmp.release()
        if ret:
            roi_mask = build_roi_mask(roi_rect, tmp.shape)
            print(f"[tracker] ROI active: {roi_rect}")
        else:
            print("[tracker] WARNING: could not read frame for ROI, skipping.")

    osc = make_osc_client(osc_ip, osc_port)
    filt = HoldAndWait()
    ma_filter = MovingAverageFilter(window_size=2)
    use_ma = False
    show_camera = True

    recorder = None
    if record_path:
        recorder = PositionRecorder(record_path)
        print(f"[tracker] Recording to {record_path}")

    panner = None
    if use_gui:
        import matplotlib.pyplot as plt
        from virtual_panner import VirtualPanner
        panner = VirtualPanner()
        plt.show(block=False)
    else:
        plt = None

    close_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))

    if debug_vision:
        cv2.namedWindow("Blob Mask", cv2.WINDOW_NORMAL)
        cv2.resizeWindow("Blob Mask", 480, 360)
        cv2.moveWindow("Blob Mask", 800, 0)
        print("[tracker] Debug vision window open. Press V to toggle at runtime.")

    cap = cv2.VideoCapture(CAMERA_INDEX)
    cap.set(cv2.CAP_PROP_FPS, fps)
    if not cap.isOpened():
        print("[tracker] ERROR: cannot open camera", CAMERA_INDEX)
        return

    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

    print(f"[tracker] Tracking started @ {fps} fps. Sending OSC to {osc_ip}:{osc_port}. Press Q to stop.")

    prev_frame_start = 0.0

    while True:
        frame_start = time.time()

        if prev_frame_start > 0:
            fps_dt = frame_start - prev_frame_start
            current_fps = int(1.0 / fps_dt) if fps_dt > 0 else 0
        else:
            current_fps = 0
        prev_frame_start = frame_start

        ret, frame = cap.read()
        if not ret:
            break

        now = time.time()

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

        blob = detect_blob(gray, threshold, roi_mask=roi_mask,
                            close_kernel=close_kernel)

        measurement = None
        if blob is not None:
            cx, cy, area, mask = blob
            measurement = pixel_to_room(cx, cy, H, R)

        x, y = filt.update(measurement, now)

        if use_ma:
            res = ma_filter.update((x, y))
            if res is not None:
                x, y = res

        else:
            ma_filter.clear()

        if recorder:
            recorder.update(now, measurement, (x, y))

        send_position(osc, x, y)

        if panner is not None:
            r = math.sqrt(x**2 + y**2)
            theta = math.atan2(y, x)
            phi = panner.slider_phi.val
            panner.update(x, y, 0.0, r, theta, phi,
                          panner.current_dbap_blur,
                          panner.current_vbap_blur,
                          panner.current_hybrid,
                          panner.current_gain)

        if debug_vision and blob is not None:
            cv2.imshow("Blob Mask", mask)
        elif debug_vision:
            empty = np.zeros(gray.shape, dtype=np.uint8)
            cv2.imshow("Blob Mask", empty)

        key = cv2.waitKey(10) & 0xFF
        if key == ord('q'):
            break
        if key == ord('b') or key == ord('B'):
            show_camera = not show_camera
            if show_camera:
                cv2.namedWindow("Camera", cv2.WINDOW_NORMAL)
                cv2.resizeWindow("Camera", 960, 540)
            else:
                cv2.destroyWindow("Camera")
        if key == ord('v') or key == ord('V'):
            if panner is None:
                import matplotlib.pyplot as plt
                from virtual_panner import VirtualPanner
                panner = VirtualPanner()
                plt.show(block=False)
            else:
                plt.close(panner.fig)
                panner = None
                plt = None

        if show_camera:
            draw_debug_overlay(frame, gray, blob, roi_mask, roi_rect,
                               boundary_pixels, x, y, measurement,
                               filt.initialized, H_inv, R, use_ma,
                               fps, current_fps, recorder, now)
            cv2.imshow("Camera", frame)

        if panner is not None and plt is not None:
            panner.fig.canvas.flush_events()

        if limit_fps:
            elapsed = time.time() - frame_start
            sleep_time = (1.0 / fps) - elapsed
            if sleep_time > 0:
                time.sleep(sleep_time)

    cap.release()
    cv2.destroyAllWindows()
    if recorder:
        recorder.close()
    print("[tracker] Stopped.")

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="IR blob tracker")
    parser.add_argument("--calibrate", action="store_true",
                        help="Run calibration routine")
    parser.add_argument("--setup-roi", action="store_true",
                        help="Draw ROI rectangle on camera feed")
    parser.add_argument("--gui", action="store_true",
                        help="Also drive the VirtualPanner GUI")
    parser.add_argument("--record", type=str, metavar="FILE",
                        help="Record positions and jitter to a CSV file")
    parser.add_argument("--threshold", type=int, default=200,
                        help="Blob detection threshold (default: 200)")

    parser.add_argument("--fps", type=int, default=TARGET_FPS, 
                        help=f"Target framerate (default: {TARGET_FPS})")
    parser.add_argument("--osc-ip", type=str, default=OSC_IP, 
                        help=f"OSC destination IP (default: {OSC_IP})")
    parser.add_argument("--osc-port", type=int, default=OSC_PORT, 
                        help=f"OSC destination port (default: {OSC_PORT})")
    parser.add_argument("--debug-vision", action="store_true",
                        help="Show binary blob mask window (threshold + closing)")
    parser.add_argument("--limit-fps", action="store_true",
                        help="Enable frame rate limiting via sleep (default: off)")

    args = parser.parse_args()

    if args.calibrate:
        run_calibration(CAMERA_INDEX, args.threshold)
    elif args.setup_roi:
        setup_roi(CAMERA_INDEX)
    else:
        run_tracker(args.threshold, args.gui, args.record, args.fps,
                    args.osc_ip, args.osc_port, args.debug_vision,
                    args.limit_fps)