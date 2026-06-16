import math
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.patches import Circle
from matplotlib.widgets import Slider
from pythonosc import udp_client

IP = "127.0.0.1"
PORT = 57120


def cartesian_to_spherical(x, y, z):
    r = math.sqrt(x**2 + y**2 + z**2)

    if r == 0:
        return 0.0, 0.0, 0.0

    azimuth = math.atan2(y, x)
    elevation = math.asin(z / r)

    return r, azimuth, elevation


def spherical_to_cartesian(r, azimuth, elevation):
    x = r * math.cos(elevation) * math.cos(azimuth)
    y = r * math.cos(elevation) * math.sin(azimuth)
    z = r * math.sin(elevation)
    return x, y, z


class VirtualPanner:
    def __init__(self):
        self.client = udp_client.SimpleUDPClient(IP, PORT)

        self.dragging = False
        self.background = None
        self.internal_update = False

        self.current_r = 0.0
        self.current_theta = 0.0
        self.current_phi = 0.0

        self.current_dbap_blur = 0.2
        self.current_vbap_blur = 0.0
        self.current_hybrid = 0.5
        self.current_gain = 1.0

        self.fig, self.ax = plt.subplots(figsize=(7, 8))

        plt.subplots_adjust(bottom=0.37)

        self.ax.set_aspect('equal')
        self.ax.set_xlim(-1.1, 1.1)
        self.ax.set_ylim(-1.1, 1.1)
        self.ax.set_title("Click & Drag to Position Source")

        self.boundary = Circle((0, 0), 1.0, fill=False, color='black', linewidth=2)
        self.ax.add_patch(self.boundary)
        self.ax.grid(True, linestyle="--", alpha=0.5)

        self.point, = self.ax.plot([0], [0], 'ro', markersize=12, animated=True)

        ax_r = plt.axes([0.2, 0.29, 0.65, 0.03])
        ax_theta = plt.axes([0.2, 0.25, 0.65, 0.03])
        ax_phi = plt.axes([0.2, 0.21, 0.65, 0.03])
        ax_hybrid = plt.axes([0.2, 0.17, 0.65, 0.03])
        ax_dbap_blur = plt.axes([0.2, 0.13, 0.65, 0.03])
        ax_vbap_spread = plt.axes([0.2, 0.09, 0.65, 0.03])
        ax_gain = plt.axes([0.2, 0.05, 0.65, 0.03])

        self.slider_r = Slider(ax_r, "Radius", -1.0, 1.0, valinit=0.0)
        self.slider_theta = Slider(ax_theta, "Azimuth", -math.pi, math.pi, valinit=math.pi / 2)
        self.slider_phi = Slider(ax_phi, "Elevation", 0, math.pi, valinit=0.0)
        self.slider_hybrid = Slider(ax_hybrid, "VBAP/DBAP influence (0=D, 1=V)", 0, 1, valinit=0.5)
        self.slider_dbap_blur = Slider(ax_dbap_blur, "DBAP blur", 0.2, 2.0, valinit=0.2)
        self.slider_vbap_blur = Slider(ax_vbap_spread, "Spread (side pull)", 0, 1, valinit=0)
        self.slider_gain = Slider(ax_gain, "Master Gain", 0.0, 2.0, valinit=1.0)

        self.fig.canvas.mpl_connect('draw_event', self.on_draw)
        self.fig.canvas.mpl_connect('button_press_event', self.on_click)
        self.fig.canvas.mpl_connect('button_release_event', self.on_release)
        self.fig.canvas.mpl_connect('motion_notify_event', self.on_drag)

        self.slider_r.on_changed(self.on_slider_change)
        self.slider_theta.on_changed(self.on_slider_change)
        self.slider_phi.on_changed(self.on_slider_change)
        self.slider_hybrid.on_changed(self.on_slider_change)
        self.slider_dbap_blur.on_changed(self.on_slider_change)
        self.slider_vbap_blur.on_changed(self.on_slider_change)
        self.slider_gain.on_changed(self.on_slider_change)

    def send_osc(self, address, args):
        self.client.send_message(address, args)

    def update(self, x, y, z, r, theta, phi, dbap_blur, vbap_spread, hybrid, gain):
        if self.background is not None:
            self.fig.canvas.restore_region(self.background)
            self.point.set_data([x], [y])
            self.ax.draw_artist(self.point)
            self.fig.canvas.blit(self.ax.bbox)

        self.current_r = r
        self.current_theta = theta
        self.current_phi = phi

        self.current_hybrid = hybrid
        self.current_vbap_blur = vbap_spread
        self.current_dbap_blur = dbap_blur
        self.current_gain = gain

        self.send_osc("/source/position/xyz", [x, y, z])
        self.send_osc("/source/control/dbapBlur", dbap_blur)
        self.send_osc("/source/control/vbapSpread", vbap_spread)
        self.send_osc("/source/control/hybridWeight", hybrid)
        self.send_osc("/source/control/gain", gain)

    def on_click(self, event):
        if event.inaxes == self.ax:
            self.dragging = True
            self.on_mouse_move(event.xdata, event.ydata, 0)

    def on_release(self, event):
        if self.dragging:
            self.internal_update = True
            self.slider_r.set_val(self.current_r)
            self.slider_theta.set_val(self.current_theta)
            self.slider_phi.set_val(self.current_phi)
            self.internal_update = False
        self.dragging = False

    def on_drag(self, event):
        if self.dragging and event.inaxes == self.ax:
            self.on_mouse_move(event.xdata, event.ydata, 0)

    def on_draw(self, event):
        self.background = self.fig.canvas.copy_from_bbox(self.ax.bbox)
        self.ax.draw_artist(self.point)

    def on_slider_change(self, val):
        if self.internal_update:
            return

        r = self.slider_r.val
        theta = self.slider_theta.val
        phi = self.slider_phi.val

        hybrid = self.slider_hybrid.val
        dbap = self.slider_dbap_blur.val
        vbap = self.slider_vbap_blur.val
        gain = self.slider_gain.val

        x, y, z = spherical_to_cartesian(r, theta, phi)

        self.update(x, y, z, r, theta, phi, dbap, vbap, hybrid, gain)

    def on_mouse_move(self, x_raw, y_raw, z_raw):
        current_z = math.sin(self.slider_phi.val) * self.slider_r.val
        z_raw = current_z

        r, theta, phi = cartesian_to_spherical(x_raw, y_raw, z_raw)

        if r > 1.0:
            r = 1.0
            x_raw, y_raw, z_raw = spherical_to_cartesian(r, theta, phi)

        self.update(x_raw, y_raw, z_raw, r, theta, phi,
                    self.current_dbap_blur, self.current_vbap_blur, self.current_hybrid, self.current_gain)


if __name__ == "__main__":

    panner = VirtualPanner()
    plt.show()
