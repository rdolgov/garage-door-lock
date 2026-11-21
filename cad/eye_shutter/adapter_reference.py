"""Place Waveshare's populated Adapter (A) STEP on the compact carrier."""
from functools import lru_cache
from pathlib import Path

import build123d as bd

import stacked_adapter as stack


STEP = Path(__file__).resolve().parent / "vendor" / "bus-servo-adapter-a.step"
CONNECTORS = {
    "Board": ("PCB", "#214e32"),
    "DC1": ("DC_barrel", "#303236"),
    "H1": ("power_terminal", "#387858"),
    "H2": ("UART_header", "#514e48"),
    "H3": ("servo_socket_1", "#e2d8b9"),
    "H5": ("servo_socket_2", "#e2d8b9"),
    "H4": ("mode_header", "#ab8945"),
    "Type_C1": ("USB_C", "#a8adb3"),
}


@lru_cache(maxsize=1)
def pcb_reference():
    """Return installed, labeled connector and PCB geometry, excluding loose cables."""
    drawing = bd.import_step(STEP)
    # Drawing Z=0 is the component-side copper plane. The vendor's short edge
    # at Y=0 carries USB and DC and points up when mounted on this carrier.
    origin = bd.Pos(stack.PCB_BACK + stack.PCB_THICKNESS,
                    stack.PCB_Y + stack.PCB_LENGTH / 2,
                    stack.PCB_BOTTOM + stack.PCB_HEIGHT)
    placed = origin * bd.Rot(0, 90, 0) * bd.Rot(0, 0, -90)
    components = []
    for component in drawing.children:
        label, color = CONNECTORS.get(component.label, (component.label, "#62666b"))
        solids = []
        for solid in component.solids():
            # The vendor USB insert has one unorientable face. OCCT fixes its
            # orientation without changing its volume or bounding box.
            if component.label == "Type_C1" and not solid.is_valid:
                solid = solid.fix()
                if not solid.is_valid:
                    raise ValueError("Could not orient the vendor USB insert")
            solids.append(placed * solid)
        # Store already-placed geometry in each leaf so project STEP exporters
        # and independent bounding-box checks see the same world coordinates.
        part = bd.Part(solids, label=label)
        part.color = bd.Color(color)
        components.append(part)
    return bd.Compound(children=components, label="Waveshare_Bus_Servo_Adapter_A")
