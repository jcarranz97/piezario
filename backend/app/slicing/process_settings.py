"""The process settings a member may change in the Lab (FR-321).

The slicers give the values; what a setting is called, where it goes and
what it accepts is written here, since their command line does not say.
Names are the short English ones known from the slicers' own windows.

It is also the list of what may be changed at all. Settings that hold
G-code or run programs are not on it and must never be: whatever is
accepted here ends up in a file sent to a printer.
"""

import json
import math
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

Kind = Literal["bool", "int", "float", "percent", "float_or_percent", "choice"]
MOST = 1000.0  # for a setting with no limit of its own


class SettingError(ValueError):
    """A change that cannot be made; the message says which and why."""


@dataclass(frozen=True)
class When:
    """What another setting must be for this one to do anything."""

    key: str
    values: tuple[str, ...]
    # True when it must be anything but those.
    other: bool = False


@dataclass(frozen=True)
class Setting:
    """One setting of a process."""

    key: str
    label: str
    kind: Kind
    tab: str
    group: str
    unit: str | None = None
    low: float = 0.0
    high: float = MOST
    choices: tuple[tuple[str, str], ...] = ()
    advanced: bool = False
    when: tuple[When, ...] = ()


def _on(*keys: str) -> tuple[When, ...]:
    return tuple(When(k, ("0", "0%", ""), other=True) for k in keys)


def _is(key: str, *values: str) -> tuple[When, ...]:
    return (When(key, values),)


def _not(key: str, *values: str) -> tuple[When, ...]:
    return (When(key, values, other=True),)


SURFACES = (
    ("monotonic", "Monotonic"),
    ("monotonicline", "Monotonic line"),
    ("rectilinear", "Rectilinear"),
    ("zig-zag", "Rectilinear"),
    ("alignedrectilinear", "Aligned rectilinear"),
    ("concentric", "Concentric"),
    ("hilbertcurve", "Hilbert curve"),
    ("archimedeanchords", "Archimedean chords"),
    ("octagramspiral", "Octagram spiral"),
)
INFILLS = (
    ("rectilinear", "Rectilinear"),
    ("zig-zag", "Rectilinear"),
    ("alignedrectilinear", "Aligned rectilinear"),
    ("zigzag", "Zig zag"),
    ("crosszag", "Cross zag"),
    ("lockedzag", "Locked zag"),
    ("line", "Line"),
    ("grid", "Grid"),
    ("triangles", "Triangles"),
    ("tri-hexagon", "Tri-hexagon"),
    ("cubic", "Cubic"),
    ("adaptivecubic", "Adaptive cubic"),
    ("quartercubic", "Quarter cubic"),
    ("supportcubic", "Support cubic"),
    ("lightning", "Lightning"),
    ("honeycomb", "Honeycomb"),
    ("3dhoneycomb", "3D honeycomb"),
    ("lateral-honeycomb", "Lateral honeycomb"),
    ("lateral-lattice", "Lateral lattice"),
    ("2dlattice", "2D lattice"),
    ("crosshatch", "Cross hatch"),
    ("tpmsd", "TPMS-D"),
    ("tpmsfk", "TPMS-FK"),
    ("gyroid", "Gyroid"),
    ("concentric", "Concentric"),
    ("hilbertcurve", "Hilbert curve"),
    ("archimedeanchords", "Archimedean chords"),
    ("octagramspiral", "Octagram spiral"),
)
IRONING = (
    ("rectilinear", "Rectilinear"),
    ("zig-zag", "Rectilinear"),
    ("concentric", "Concentric"),
)

_all: list[Setting] = []


class _Group:
    """Adds settings to one group of one tab."""

    def __init__(self, tab: str, group: str) -> None:
        self.tab, self.group = tab, group

    def __call__(  # noqa: PLR0913 — a table row
        self,
        key: str,
        label: str,
        kind: Kind,
        *,
        unit: str | None = None,
        low: float = 0.0,
        high: float = MOST,
        choices: tuple[tuple[str, str], ...] = (),
        advanced: bool = False,
        when: tuple[When, ...] = (),
    ) -> None:
        _all.append(
            Setting(
                key,
                label,
                kind,
                self.tab,
                self.group,
                unit,
                low,
                high,
                choices,
                advanced,
                when,
            )
        )


# fmt: off
# ruff: noqa: E501 — a table, one setting to a line
# --- Quality ------------------------------------------------------------------

add = _Group("Quality", "Layer height")
add("layer_height", "Layer height", "float", unit="mm", low=0.04, high=2)
add("initial_layer_print_height", "First layer height", "float", unit="mm", low=0.05, high=2)

add = _Group("Quality", "Line width")
_W = {"unit": "mm or %", "high": 2.5}
add("line_width", "Default", "float_or_percent", **_W)
add("initial_layer_line_width", "First layer", "float_or_percent", **_W)
add("outer_wall_line_width", "Outer wall", "float_or_percent", **_W)
add("inner_wall_line_width", "Inner wall", "float_or_percent", **_W)
add("top_surface_line_width", "Top surface", "float_or_percent", **_W)
add("sparse_infill_line_width", "Sparse infill", "float_or_percent", **_W)
add("internal_solid_infill_line_width", "Internal solid infill", "float_or_percent", **_W)
add("support_line_width", "Support", "float_or_percent", **_W)

add = _Group("Quality", "Seam")
add("seam_position", "Seam position", "choice", choices=(
    ("nearest", "Nearest"), ("aligned", "Aligned"), ("aligned_back", "Aligned back"),
    ("back", "Back"), ("random", "Random")))
add("staggered_inner_seams", "Staggered inner seams", "bool", advanced=True)
add("seam_gap", "Seam gap", "float_or_percent", unit="mm or %", advanced=True)
add("seam_slope_type", "Scarf joint seam", "choice", advanced=True, choices=(
    ("none", "None"), ("external", "Contour"), ("all", "Contour and hole")))
_scarf = _not("seam_slope_type", "none")
add("seam_slope_conditional", "Conditional scarf joint", "bool", advanced=True, when=_scarf)
add("scarf_angle_threshold", "Conditional angle threshold", "int", unit="°", high=180, advanced=True, when=(*_scarf, *_on("seam_slope_conditional")))
add("scarf_joint_speed", "Scarf joint speed", "float_or_percent", unit="mm/s or %", low=1, advanced=True, when=_scarf)
add("seam_slope_start_height", "Scarf start height", "float_or_percent", unit="mm or %", advanced=True, when=_scarf)
add("seam_slope_entire_loop", "Scarf around entire wall", "bool", advanced=True, when=_scarf)
add("seam_slope_min_length", "Scarf length", "float", unit="mm", advanced=True, when=_scarf)
add("seam_slope_steps", "Scarf steps", "int", low=1, high=200, advanced=True, when=_scarf)
add("seam_slope_inner_walls", "Scarf joint for inner walls", "bool", advanced=True, when=_scarf)
add("wipe_on_loops", "Wipe on loops", "bool", advanced=True)
add("wipe_before_external_loop", "Wipe before external loop", "bool", advanced=True)
add("wipe_speed", "Wipe speed", "float_or_percent", unit="mm/s or %", low=0.01, advanced=True)

add = _Group("Quality", "Precision")
add("slice_closing_radius", "Slice gap closing radius", "float", unit="mm", high=10, advanced=True)
add("resolution", "Resolution", "float", unit="mm", low=0.001, high=1, advanced=True)
add("enable_arc_fitting", "Arc fitting", "bool", advanced=True)
add("xy_hole_compensation", "X-Y hole compensation", "float", unit="mm", low=-5, high=5, advanced=True)
add("xy_contour_compensation", "X-Y contour compensation", "float", unit="mm", low=-5, high=5, advanced=True)
add("elefant_foot_compensation", "Elephant foot compensation", "float", unit="mm", high=5, advanced=True)
add("elefant_foot_compensation_layers", "Elephant foot compensation layers", "int", unit="layers", low=1, high=30, advanced=True, when=_on("elefant_foot_compensation"))
add("precise_outer_wall", "Precise wall", "bool")
add("precise_z_height", "Precise Z height", "bool", advanced=True)
add("hole_to_polyhole", "Convert holes to polyholes", "bool", advanced=True)
add("hole_to_polyhole_threshold", "Polyhole detection margin", "float_or_percent", unit="mm or %", advanced=True, when=_on("hole_to_polyhole"))
add("hole_to_polyhole_twisted", "Polyhole twist", "bool", advanced=True, when=_on("hole_to_polyhole"))

add = _Group("Quality", "Ironing")
add("ironing_type", "Ironing type", "choice", choices=(
    ("no ironing", "No ironing"), ("top", "Top surfaces"),
    ("topmost", "Topmost surface"), ("solid", "All solid layers")))
_iron = _not("ironing_type", "no ironing")
add("ironing_pattern", "Ironing pattern", "choice", choices=IRONING, advanced=True, when=_iron)
add("ironing_flow", "Ironing flow", "percent", unit="%", high=100, advanced=True, when=_iron)
add("ironing_spacing", "Ironing line spacing", "float", unit="mm", low=0.01, high=1, advanced=True, when=_iron)
add("ironing_inset", "Ironing inset", "float", unit="mm", high=100, advanced=True, when=_iron)
add("ironing_angle", "Ironing angle", "float", unit="°", low=-1, high=359, advanced=True, when=_iron)
add("ironing_direction", "Ironing direction", "float", unit="°", high=360, advanced=True, when=_iron)

add = _Group("Quality", "Wall generator")
add("wall_generator", "Wall generator", "choice", choices=(
    ("classic", "Classic"), ("arachne", "Arachne")))
_arachne = _is("wall_generator", "arachne")
add("wall_transition_angle", "Wall transitioning threshold angle", "float", unit="°", low=1, high=59, advanced=True, when=_arachne)
add("wall_transition_filter_deviation", "Wall transitioning filter margin", "percent", unit="%", advanced=True, when=_arachne)
add("wall_transition_length", "Wall transition length", "percent", unit="%", advanced=True, when=_arachne)
add("wall_distribution_count", "Wall distribution count", "int", low=1, high=100, advanced=True, when=_arachne)
add("initial_layer_min_bead_width", "First layer minimum wall width", "percent", unit="%", advanced=True, when=_arachne)
add("min_bead_width", "Minimum wall width", "percent", unit="%", advanced=True, when=_arachne)
add("min_feature_size", "Minimum feature size", "percent", unit="%", advanced=True, when=_arachne)
add("min_length_factor", "Minimum wall length", "float", high=25, advanced=True, when=_arachne)

add = _Group("Quality", "Walls and surfaces")
add("wall_sequence", "Order of walls", "choice", choices=(
    ("inner wall/outer wall", "Inner/Outer"), ("outer wall/inner wall", "Outer/Inner"),
    ("inner-outer-inner wall", "Inner/Outer/Inner")))
add("is_infill_first", "Print infill first", "bool", advanced=True)
add("wall_direction", "Wall loop direction", "choice", advanced=True, choices=(
    ("auto", "Auto"), ("ccw", "Counter clockwise"), ("cw", "Clockwise")))
add("print_flow_ratio", "Flow ratio", "float", low=0.01, high=2, advanced=True)
add("top_solid_infill_flow_ratio", "Top surface flow ratio", "float", high=2, advanced=True)
add("bottom_solid_infill_flow_ratio", "Bottom surface flow ratio", "float", high=2, advanced=True)
add("only_one_wall_top", "Only one wall on top surfaces", "bool")
add("top_one_wall_type", "Only one wall on top surfaces", "choice", choices=(
    ("not apply", "Not applied"), ("all top", "Top surfaces"), ("topmost", "Topmost surface")))
add("min_width_top_surface", "One wall threshold", "float_or_percent", unit="mm or %", advanced=True, when=_on("only_one_wall_top"))
add("top_area_threshold", "Top area threshold", "percent", unit="%", advanced=True)
add("only_one_wall_first_layer", "Only one wall on first layer", "bool")
add("reduce_crossing_wall", "Avoid crossing walls", "bool")
add("max_travel_detour_distance", "Max detour length", "float_or_percent", unit="mm or %", advanced=True, when=_on("reduce_crossing_wall"))
add("small_area_infill_flow_compensation", "Small area flow compensation", "bool", advanced=True)

add = _Group("Quality", "Bridging")
add("bridge_flow", "External bridge flow ratio", "float", low=0.1, high=2, advanced=True)
add("internal_bridge_flow", "Internal bridge flow ratio", "float", high=2, advanced=True)
add("bridge_density", "External bridge density", "percent", unit="%", low=10, high=125, advanced=True)
add("internal_bridge_density", "Internal bridge density", "percent", unit="%", low=10, high=100, advanced=True)
add("thick_bridges", "Thick external bridges", "bool", advanced=True)
add("thick_internal_bridges", "Thick internal bridges", "bool", advanced=True)
add("enable_extra_bridge_layer", "Extra bridge layers", "choice", advanced=True, choices=(
    ("disabled", "Disabled"), ("external_bridge_only", "External bridge only"),
    ("internal_bridge_only", "Internal bridge only"), ("apply_to_all", "Apply to all")))
add("dont_filter_internal_bridges", "Filter out small internal bridges", "choice", advanced=True, choices=(
    ("disabled", "Filter"), ("limited", "Limited filtering"), ("nofilter", "No filtering")))
add("counterbore_hole_bridging", "Bridge counterbore holes", "choice", advanced=True, choices=(
    ("none", "None"), ("partiallybridge", "Partially bridged"),
    ("sacrificiallayer", "Sacrificial layer")))

add = _Group("Quality", "Overhangs")
add("detect_overhang_wall", "Detect overhang walls", "bool", advanced=True)
add("make_overhang_printable", "Make overhangs printable", "bool", advanced=True)
add("make_overhang_printable_angle", "Overhangs printable: maximum angle", "float", unit="°", high=90, advanced=True, when=_on("make_overhang_printable"))
add("make_overhang_printable_hole_size", "Overhangs printable: hole area", "float", unit="mm²", advanced=True, when=_on("make_overhang_printable"))
add("extra_perimeters_on_overhangs", "Extra perimeters on overhangs", "bool", advanced=True)
add("overhang_reverse", "Reverse on even", "bool", advanced=True)
add("overhang_reverse_internal_only", "Reverse only internal perimeters", "bool", advanced=True, when=_on("overhang_reverse"))
add("overhang_reverse_threshold", "Reverse threshold", "float_or_percent", unit="mm or %", advanced=True, when=_on("overhang_reverse"))

# --- Strength -----------------------------------------------------------------

add = _Group("Strength", "Walls")
add("wall_loops", "Wall loops", "int", high=100)
add("alternate_extra_wall", "Alternate extra wall", "bool", advanced=True)
add("detect_thin_wall", "Detect thin walls", "bool", when=_is("wall_generator", "classic"))
add("embedding_wall_into_infill", "Embed walls into infill", "bool", advanced=True)

add = _Group("Strength", "Top and bottom shells")
add("top_surface_pattern", "Top surface pattern", "choice", choices=SURFACES)
add("top_surface_density", "Top surface density", "percent", unit="%", high=100, advanced=True)
add("top_shell_layers", "Top shell layers", "int", unit="layers", high=100)
add("top_shell_thickness", "Top shell thickness", "float", unit="mm", high=100)
add("bottom_surface_pattern", "Bottom surface pattern", "choice", choices=SURFACES)
add("bottom_surface_density", "Bottom surface density", "percent", unit="%", low=10, high=100, advanced=True)
add("bottom_shell_layers", "Bottom shell layers", "int", unit="layers", high=100)
add("bottom_shell_thickness", "Bottom shell thickness", "float", unit="mm", high=100)
add("internal_solid_infill_pattern", "Internal solid infill pattern", "choice", choices=SURFACES, advanced=True)
add("top_bottom_infill_wall_overlap", "Top/bottom infill and wall overlap", "percent", unit="%", high=100, advanced=True)

add = _Group("Strength", "Infill")
add("sparse_infill_density", "Sparse infill density", "percent", unit="%", high=100)
_infill = _on("sparse_infill_density")
add("sparse_infill_pattern", "Sparse infill pattern", "choice", choices=INFILLS, when=_infill)
add("fill_multiline", "Fill multiline", "int", low=1, high=10, advanced=True, when=_infill)
add("infill_direction", "Sparse infill direction", "float", unit="°", high=360, advanced=True, when=_infill)
add("solid_infill_direction", "Solid infill direction", "float", unit="°", high=360, advanced=True)
add("infill_wall_overlap", "Infill and wall overlap", "percent", unit="%", high=100, advanced=True)
add("infill_anchor", "Sparse infill anchor length", "float_or_percent", unit="mm or %", advanced=True, when=_infill)
add("infill_anchor_max", "Maximum infill anchor length", "float_or_percent", unit="mm or %", advanced=True, when=_infill)
add("sparse_infill_anchor", "Sparse infill anchor length", "float_or_percent", unit="mm or %", advanced=True, when=_infill)
add("sparse_infill_anchor_max", "Maximum infill anchor length", "float_or_percent", unit="mm or %", advanced=True, when=_infill)
add("filter_out_gap_fill", "Filter out tiny gaps", "float", unit="mm", advanced=True)
add("gap_fill_target", "Apply gap fill", "choice", advanced=True, choices=(
    ("everywhere", "Everywhere"), ("topbottom", "Top and bottom surfaces"),
    ("nowhere", "Nowhere")))
_locked = _is("sparse_infill_pattern", "lockedzag")
add("infill_lock_depth", "Infill lock depth", "float", unit="mm", advanced=True, when=_locked)
add("skin_infill_depth", "Skin infill depth", "float", unit="mm", advanced=True, when=_locked)
add("skin_infill_density", "Skin infill density", "percent", unit="%", high=100, advanced=True, when=_locked)
add("skeleton_infill_density", "Skeleton infill density", "percent", unit="%", high=100, advanced=True, when=_locked)
add("infill_shift_step", "Infill shift step", "float", unit="mm", high=10, advanced=True, when=_is("sparse_infill_pattern", "crosszag", "lockedzag"))

add = _Group("Strength", "Infill and bridges")
add("bridge_angle", "External bridge infill direction", "float", unit="°", high=360, advanced=True)
add("internal_bridge_angle", "Internal bridge infill direction", "float", unit="°", high=360, advanced=True)
add("minimum_sparse_infill_area", "Minimum sparse infill threshold", "float", unit="mm²", advanced=True)
add("infill_combination", "Infill combination", "bool", advanced=True)
add("infill_combination_max_layer_height", "Infill combination max layer height", "float_or_percent", unit="mm or %", advanced=True, when=_on("infill_combination"))
add("detect_narrow_internal_solid_infill", "Detect narrow internal solid infill", "bool", advanced=True)
add("ensure_vertical_shell_thickness", "Ensure vertical shell thickness", "choice", advanced=True, choices=(
    ("none", "None"), ("ensure_critical_only", "Critical only"),
    ("ensure_moderate", "Moderate"), ("ensure_all", "All"),
    ("disabled", "Disabled"), ("partial", "Partial"), ("enabled", "Enabled")))

# --- Speed --------------------------------------------------------------------

add = _Group("Speed", "First layer speed")
_V = {"unit": "mm/s", "low": 1.0}
_VP = {"unit": "mm/s or %", "low": 1.0}
_V0 = {"unit": "mm/s"}
add("initial_layer_speed", "First layer", "float", **_V)
add("initial_layer_infill_speed", "First layer infill", "float", **_V)
add("initial_layer_travel_speed", "First layer travel", "float_or_percent", **_VP, advanced=True)
add("slow_down_layers", "Number of slow layers", "int", unit="layers", advanced=True)

add = _Group("Speed", "Other layers speed")
add("outer_wall_speed", "Outer wall", "float", **_V)
add("inner_wall_speed", "Inner wall", "float", **_V)
add("small_perimeter_speed", "Small perimeters", "float_or_percent", **_VP)
add("small_perimeter_threshold", "Small perimeters threshold", "float", unit="mm", advanced=True)
add("sparse_infill_speed", "Sparse infill", "float", **_V)
add("internal_solid_infill_speed", "Internal solid infill", "float", **_V)
add("vertical_shell_speed", "Vertical shell", "float_or_percent", **_VP, advanced=True)
add("top_surface_speed", "Top surface", "float", **_V)
add("gap_infill_speed", "Gap infill", "float", **_V)
add("ironing_speed", "Ironing", "float", **_V, when=_iron)
add("support_speed", "Support", "float", **_V, when=_on("enable_support"))
add("support_interface_speed", "Support interface", "float", **_V, when=_on("enable_support"))

add = _Group("Speed", "Overhang speed")
add("enable_overhang_speed", "Slow down for overhangs", "bool")
_slow = _on("enable_overhang_speed")
add("slowdown_for_curled_perimeters", "Slow down for curled perimeters", "bool", advanced=True, when=_slow)
add("overhang_1_4_speed", "Overhang 10% to 25%", "float_or_percent", unit="mm/s or %", when=_slow)
add("overhang_2_4_speed", "Overhang 25% to 50%", "float_or_percent", unit="mm/s or %", when=_slow)
add("overhang_3_4_speed", "Overhang 50% to 75%", "float_or_percent", unit="mm/s or %", when=_slow)
add("overhang_4_4_speed", "Overhang 75% to 100%", "float_or_percent", unit="mm/s or %", when=_slow)
add("bridge_speed", "External bridge", "float", **_V)
add("internal_bridge_speed", "Internal bridge", "float_or_percent", **_VP, advanced=True)

add = _Group("Speed", "Travel speed")
add("travel_speed", "Travel", "float", **_V)

add = _Group("Speed", "Acceleration")
_A = {"unit": "mm/s²", "high": 100000.0, "advanced": True}
_AP = {"unit": "mm/s² or %", "high": 100000.0, "advanced": True}
add("default_acceleration", "Normal printing", "float", **_A)
add("outer_wall_acceleration", "Outer wall", "float", **_A)
add("inner_wall_acceleration", "Inner wall", "float", **_A)
add("bridge_acceleration", "Bridge", "float_or_percent", **_AP)
add("sparse_infill_acceleration", "Sparse infill", "float_or_percent", **_AP)
add("internal_solid_infill_acceleration", "Internal solid infill", "float_or_percent", **_AP)
add("initial_layer_acceleration", "First layer", "float", **_A)
add("top_surface_acceleration", "Top surface", "float", **_A)
add("travel_acceleration", "Travel", "float", **_A)

add = _Group("Speed", "Jerk")
_J = {"unit": "mm/s", "advanced": True}
add("default_jerk", "Default", "float", **_J)
add("outer_wall_jerk", "Outer wall", "float", **_J)
add("inner_wall_jerk", "Inner wall", "float", **_J)
add("infill_jerk", "Infill", "float", **_J)
add("top_surface_jerk", "Top surface", "float", **_J)
add("initial_layer_jerk", "First layer", "float", **_J)
add("travel_jerk", "Travel", "float", **_J)

add = _Group("Speed", "Flow smoothing")
add("max_volumetric_extrusion_rate_slope", "Extrusion rate smoothing", "float", unit="mm³/s²", advanced=True)
_smooth = _on("max_volumetric_extrusion_rate_slope")
add("max_volumetric_extrusion_rate_slope_segment_length", "Smoothing segment length", "float", unit="mm", low=0.5, advanced=True, when=_smooth)
add("extrusion_rate_smoothing_external_perimeter_only", "Apply only on external features", "bool", advanced=True, when=_smooth)

# --- Support ------------------------------------------------------------------

add = _Group("Support", "Support")
add("enable_support", "Enable support", "bool")
_sup = _on("enable_support")
add("support_type", "Type", "choice", when=_sup, choices=(
    ("normal(auto)", "Normal (auto)"), ("tree(auto)", "Tree (auto)"),
    ("normal(manual)", "Normal (manual)"), ("tree(manual)", "Tree (manual)")))
add("support_style", "Style", "choice", when=_sup, choices=(
    ("default", "Default"), ("grid", "Grid"), ("snug", "Snug"),
    ("organic", "Tree organic"), ("tree_organic", "Tree organic"),
    ("tree_slim", "Tree slim"), ("tree_strong", "Tree strong"),
    ("tree_hybrid", "Tree hybrid")))
add("support_threshold_angle", "Threshold angle", "int", unit="°", high=90, when=_sup)
add("support_threshold_overlap", "Threshold overlap", "float_or_percent", unit="mm or %", advanced=True, when=(*_sup, When("support_threshold_angle", ("0",))))
add("support_on_build_plate_only", "On build plate only", "bool", when=_sup)
add("support_critical_regions_only", "Support critical regions only", "bool", advanced=True, when=_sup)
add("support_remove_small_overhang", "Ignore small overhangs", "bool", advanced=True, when=_sup)
add("enforce_support_layers", "Enforce support for the first layers", "int", unit="layers", high=5000, advanced=True)

add = _Group("Support", "Raft")
add("raft_layers", "Raft layers", "int", unit="layers", high=100)
_raft = _on("raft_layers")
add("raft_contact_distance", "Raft contact Z distance", "float", unit="mm", high=10, when=_raft)
add("raft_first_layer_density", "First layer density", "percent", unit="%", low=10, high=100, advanced=True)
add("raft_first_layer_expansion", "First layer expansion", "float", unit="mm", low=-1, high=100, advanced=True)
add("raft_expansion", "Raft expansion", "float", unit="mm", high=100, advanced=True, when=_raft)

add = _Group("Support", "Distances and patterns")
add("support_top_z_distance", "Top Z distance", "float", unit="mm", high=10, when=_sup)
add("support_bottom_z_distance", "Bottom Z distance", "float", unit="mm", high=10, when=_sup)
add("support_base_pattern", "Base pattern", "choice", when=_sup, choices=(
    ("default", "Default"), ("rectilinear", "Rectilinear"),
    ("rectilinear-grid", "Rectilinear grid"), ("honeycomb", "Honeycomb"),
    ("lightning", "Lightning"), ("hollow", "Hollow")))
add("support_base_pattern_spacing", "Base pattern spacing", "float", unit="mm", high=100, when=_sup)
add("support_angle", "Pattern angle", "float", unit="°", high=359, advanced=True, when=_sup)
add("support_interface_top_layers", "Top interface layers", "int", unit="layers", high=100, when=_sup)
add("support_interface_bottom_layers", "Bottom interface layers", "int", unit="layers", low=-1, high=100, when=_sup)
add("support_interface_pattern", "Interface pattern", "choice", when=_sup, choices=(
    ("auto", "Default"), ("rectilinear", "Rectilinear"), ("concentric", "Concentric"),
    ("rectilinear_interlaced", "Rectilinear interlaced"), ("grid", "Grid")))
add("support_interface_spacing", "Top interface spacing", "float", unit="mm", high=100, when=_sup)
add("support_bottom_interface_spacing", "Bottom interface spacing", "float", unit="mm", high=100, advanced=True, when=_sup)
add("support_interface_loop_pattern", "Interface use loop pattern", "bool", advanced=True, when=_sup)
add("support_expansion", "Normal support expansion", "float", unit="mm", low=-100, high=100, advanced=True, when=_sup)
add("support_object_xy_distance", "Support/object XY distance", "float", unit="mm", high=10, when=_sup)
add("support_object_first_layer_gap", "Support/object first layer gap", "float", unit="mm", high=10, advanced=True, when=_sup)
add("bridge_no_support", "Don't support bridges", "bool", when=_sup)
add("max_bridge_length", "Max bridge length", "float", unit="mm", advanced=True, when=_sup)
add("independent_support_layer_height", "Independent support layer height", "bool", advanced=True, when=_sup)

add = _Group("Support", "Support ironing")
add("support_ironing", "Ironing support interface", "bool", advanced=True, when=_sup)
add("enable_support_ironing", "Ironing support interface", "bool", advanced=True, when=_sup)
add("support_ironing_pattern", "Support ironing pattern", "choice", choices=IRONING, advanced=True, when=_sup)
add("support_ironing_flow", "Support ironing flow", "percent", unit="%", high=100, advanced=True, when=_sup)
add("support_ironing_spacing", "Support ironing line spacing", "float", unit="mm", low=0.01, high=1, advanced=True, when=_sup)

add = _Group("Support", "Tree support")
add("tree_support_tip_diameter", "Tip diameter", "float", unit="mm", low=0.1, high=100, advanced=True, when=_sup)
add("tree_support_branch_distance", "Branch distance", "float", unit="mm", low=1, high=10, advanced=True, when=_sup)
add("tree_support_branch_distance_organic", "Branch distance (organic)", "float", unit="mm", low=0.5, high=10, advanced=True, when=_sup)
add("tree_support_top_rate", "Branch density (organic)", "percent", unit="%", low=5, high=35, advanced=True, when=_sup)
add("tree_support_branch_diameter", "Branch diameter", "float", unit="mm", low=1, high=10, advanced=True, when=_sup)
add("tree_support_branch_diameter_organic", "Branch diameter (organic)", "float", unit="mm", low=1, high=10, advanced=True, when=_sup)
add("tree_support_branch_diameter_angle", "Branch diameter angle", "float", unit="°", high=15, advanced=True, when=_sup)
add("tree_support_branch_angle", "Branch angle", "float", unit="°", high=60, advanced=True, when=_sup)
add("tree_support_branch_angle_organic", "Branch angle (organic)", "float", unit="°", high=60, advanced=True, when=_sup)
add("tree_support_angle_slow", "Preferred branch angle", "float", unit="°", low=10, high=85, advanced=True, when=_sup)
add("tree_support_auto_brim", "Auto brim width", "bool", advanced=True, when=_sup)
add("tree_support_brim_width", "Tree support brim width", "float", unit="mm", high=100, advanced=True, when=(*_sup, When("tree_support_auto_brim", ("0",))))
add("tree_support_wall_count", "Support wall loops", "int", low=-1, high=2, advanced=True, when=_sup)

# --- Multimaterial ------------------------------------------------------------

add = _Group("Multimaterial", "Prime tower")
add("enable_prime_tower", "Enable prime tower", "bool")
_tower = _on("enable_prime_tower")
add("prime_tower_width", "Width", "float", unit="mm", low=2, when=_tower)
add("prime_volume", "Prime volume", "float", unit="mm³", low=1, when=_tower)
add("prime_tower_brim_width", "Brim width", "float", unit="mm", low=-1, high=100, when=_tower)
add("wipe_tower_rotation_angle", "Rotation angle", "float", unit="°", low=-360, high=360, advanced=True, when=_tower)
add("wipe_tower_bridging", "Maximal bridging distance", "float", unit="mm", high=100, advanced=True, when=_tower)
add("wipe_tower_extra_spacing", "Purge lines spacing", "percent", unit="%", low=100, high=300, advanced=True, when=_tower)
add("wipe_tower_extra_flow", "Extra flow for purge", "percent", unit="%", low=100, high=300, advanced=True, when=_tower)
add("wipe_tower_max_purge_speed", "Maximum print speed", "float", unit="mm/s", low=10, advanced=True, when=_tower)
add("prime_tower_max_speed", "Maximum print speed", "float", unit="mm/s", low=10, advanced=True, when=_tower)
add("wipe_tower_wall_type", "Wall type", "choice", advanced=True, when=_tower, choices=(
    ("rectangle", "Rectangle"), ("cone", "Cone"), ("rib", "Rib")))
add("wipe_tower_cone_angle", "Stabilization cone apex angle", "float", unit="°", high=90, advanced=True, when=(*_tower, *_is("wipe_tower_wall_type", "cone")))
_rib = (*_tower, *_is("wipe_tower_wall_type", "rib"))
add("wipe_tower_extra_rib_length", "Extra rib length", "float", unit="mm", high=300, advanced=True, when=_rib)
add("wipe_tower_rib_width", "Rib width", "float", unit="mm", high=300, advanced=True, when=_rib)
add("wipe_tower_fillet_wall", "Fillet wall", "bool", advanced=True, when=_rib)
add("prime_tower_rib_wall", "Rib wall", "bool", advanced=True, when=_tower)
add("prime_tower_rib_width", "Rib width", "float", unit="mm", high=300, advanced=True, when=(*_tower, *_on("prime_tower_rib_wall")))
add("prime_tower_extra_rib_length", "Extra rib length", "float", unit="mm", high=300, advanced=True, when=(*_tower, *_on("prime_tower_rib_wall")))
add("prime_tower_skip_points", "Skip points", "bool", advanced=True, when=_tower)
add("wipe_tower_no_sparse_layers", "No sparse layers", "bool", advanced=True, when=_tower)

add = _Group("Multimaterial", "Filament for features")
add("wall_filament", "Walls", "int", high=16, advanced=True)
add("sparse_infill_filament", "Infill", "int", high=16, advanced=True)
add("solid_infill_filament", "Solid infill", "int", high=16, advanced=True)
add("support_filament", "Support/raft base", "int", high=16, when=_sup)
add("support_interface_filament", "Support/raft interface", "int", high=16, when=_sup)
add("support_interface_not_for_body", "Avoid interface filament for base", "bool", advanced=True, when=_sup)

add = _Group("Multimaterial", "Ooze prevention")
add("ooze_prevention", "Enable", "bool", advanced=True)
add("standby_temperature_delta", "Temperature variation", "int", unit="°C", low=-273, high=100, advanced=True, when=_on("ooze_prevention"))
add("preheat_time", "Preheat time", "float", unit="s", high=120, advanced=True, when=_on("ooze_prevention"))

add = _Group("Multimaterial", "Flush options")
add("flush_into_infill", "Flush into objects' infill", "bool")
add("flush_into_objects", "Flush into this object", "bool")
add("flush_into_support", "Flush into objects' support", "bool")

add = _Group("Multimaterial", "Interlocking")
add("interlocking_beam", "Use beam interlocking", "bool", advanced=True)
_beam = _on("interlocking_beam")
add("interlocking_beam_width", "Interlocking beam width", "float", unit="mm", low=0.01, high=100, advanced=True, when=_beam)
add("interlocking_orientation", "Interlocking direction", "float", unit="°", high=360, advanced=True, when=_beam)
add("interlocking_beam_layer_count", "Interlocking beam layers", "int", low=1, high=100, advanced=True, when=_beam)
add("interlocking_depth", "Interlocking depth", "int", low=1, high=100, advanced=True, when=_beam)
add("interlocking_boundary_avoidance", "Interlocking boundary avoidance", "int", high=100, advanced=True, when=_beam)
add("mmu_segmented_region_max_width", "Maximum width of a segmented region", "float", unit="mm", high=100, advanced=True)
add("mmu_segmented_region_interlocking_depth", "Interlocking depth of a segmented region", "float", unit="mm", high=100, advanced=True)

# --- Others -------------------------------------------------------------------

add = _Group("Others", "Skirt")
add("skirt_loops", "Skirt loops", "int", high=10)
_skirt = _on("skirt_loops")
add("skirt_height", "Skirt height", "int", unit="layers", low=1, high=10000, when=_skirt)
add("skirt_distance", "Skirt distance", "float", unit="mm", high=60, advanced=True, when=_skirt)
add("skirt_type", "Skirt type", "choice", advanced=True, when=_skirt, choices=(
    ("combined", "Combined"), ("perobject", "Per object")))
add("skirt_start_angle", "Skirt start point", "float", unit="°", low=-180, high=180, advanced=True, when=_skirt)
add("skirt_speed", "Skirt speed", "float", unit="mm/s", advanced=True, when=_skirt)
add("min_skirt_length", "Skirt minimum extrusion length", "float", unit="mm", advanced=True, when=_skirt)
add("draft_shield", "Draft shield", "choice", advanced=True, choices=(
    ("disabled", "Disabled"), ("limited", "Limited"), ("enabled", "Enabled")))

add = _Group("Others", "Brim")
add("brim_type", "Brim type", "choice", choices=(
    ("auto_brim", "Auto"), ("brim_ears", "Mouse ear"), ("outer_only", "Outer brim only"),
    ("inner_only", "Inner brim only"), ("outer_and_inner", "Outer and inner brim"),
    ("no_brim", "No brim")))
add("brim_width", "Brim width", "float", unit="mm", high=100, when=_not("brim_type", "auto_brim", "no_brim"))
add("brim_object_gap", "Brim-object gap", "float", unit="mm", high=2, when=_not("brim_type", "no_brim"))
_ears = _is("brim_type", "brim_ears")
add("brim_ears_max_angle", "Brim ears max angle", "float", unit="°", high=180, advanced=True, when=_ears)
add("brim_ears_detection_length", "Brim ears detection radius", "float", unit="mm", advanced=True, when=_ears)

add = _Group("Others", "Special mode")
add("slicing_mode", "Slicing mode", "choice", advanced=True, choices=(
    ("regular", "Regular"), ("even_odd", "Even-odd"), ("close_holes", "Close holes")))
add("print_sequence", "Print sequence", "choice", choices=(
    ("by layer", "By layer"), ("by object", "By object")))
add("print_order", "Intra-layer order", "choice", advanced=True, choices=(
    ("default", "Default"), ("as_obj_list", "As object list")))
add("spiral_mode", "Spiral vase", "bool")
_spiral = _on("spiral_mode")
add("spiral_mode_smooth", "Smooth spiral", "bool", advanced=True, when=_spiral)
add("spiral_mode_max_xy_smoothing", "Max XY smoothing", "float_or_percent", unit="mm or %", advanced=True, when=(*_spiral, *_on("spiral_mode_smooth")))
add("timelapse_type", "Timelapse", "choice", advanced=True, choices=(
    ("0", "Traditional"), ("1", "Smooth")))

add = _Group("Others", "Fuzzy skin")
add("fuzzy_skin", "Fuzzy skin", "choice", choices=(
    ("none", "None"), ("external", "Contour"), ("all", "Contour and hole"),
    ("allwalls", "All walls")))
_fuzzy = _not("fuzzy_skin", "none")
add("fuzzy_skin_mode", "Fuzzy skin generator mode", "choice", advanced=True, when=_fuzzy, choices=(
    ("displacement", "Displacement"), ("extrusion", "Extrusion"), ("combined", "Combined")))
add("fuzzy_skin_noise_type", "Fuzzy skin noise type", "choice", advanced=True, when=_fuzzy, choices=(
    ("classic", "Classic"), ("perlin", "Perlin"), ("billow", "Billow"),
    ("ridgedmulti", "Ridged multifractal"), ("voronoi", "Voronoi")))
add("fuzzy_skin_point_distance", "Fuzzy skin point distance", "float", unit="mm", low=0.05, high=5, when=_fuzzy)
add("fuzzy_skin_thickness", "Fuzzy skin thickness", "float", unit="mm", high=1, when=_fuzzy)
_noise = (*_fuzzy, *_not("fuzzy_skin_noise_type", "classic"))
add("fuzzy_skin_scale", "Fuzzy skin feature size", "float", unit="mm", low=0.1, high=500, advanced=True, when=_noise)
add("fuzzy_skin_octaves", "Fuzzy skin noise octaves", "int", low=1, high=10, advanced=True, when=_noise)
add("fuzzy_skin_persistence", "Fuzzy skin noise persistence", "float", low=0.01, high=1, advanced=True, when=_noise)
add("fuzzy_skin_first_layer", "Apply fuzzy skin to first layer", "bool", when=_fuzzy)

add = _Group("Others", "G-code output")
add("reduce_infill_retraction", "Reduce infill retraction", "bool", advanced=True)
add("reduce_infill_retraction_mode", "Reduce infill retraction", "choice", advanced=True, choices=(
    ("Disabled", "Disabled"), ("Auto", "Auto"), ("Enabled", "Enabled")))
add("exclude_object", "Exclude objects", "bool", advanced=True)
# fmt: on

SETTINGS: dict[str, Setting] = {s.key: s for s in _all}

# --------------------------------------------------------------------------
# Values.
# --------------------------------------------------------------------------

_NUMBER = re.compile(r"-?\d{1,7}(?:\.\d{1,6})?")


def one(value: object) -> str:
    """A setting's value as text; the first, where it keeps one per extruder."""
    if isinstance(value, list):
        value = value[0] if value else ""
    return str(value)


def _plain(number: float) -> str:
    return f"{number:.6f}".rstrip("0").rstrip(".")


def clean(key: str, value: str) -> str:
    """A change as the slicer writes it, or why it cannot be made."""
    s = SETTINGS.get(key)
    if s is None:
        msg = f"{key!r} cannot be changed here."
        raise SettingError(msg)
    text = value.strip()
    if s.kind == "bool":
        if text not in {"0", "1"}:
            msg = f"{s.label}: on or off."
            raise SettingError(msg)
        return text
    if s.kind == "choice":
        if text not in {c for c, _ in s.choices}:
            msg = f"{s.label}: {text[:40]!r} is not one of its choices."
            raise SettingError(msg)
        return text
    percent = text.endswith("%")
    digits = text.removesuffix("%").strip()
    number = float(digits) if _NUMBER.fullmatch(digits) else math.nan
    if math.isnan(number) or (
        percent and s.kind not in {"percent", "float_or_percent"}
    ):
        msg = f"{s.label}: {text[:40]!r} is not a valid value."
        raise SettingError(msg)
    if s.kind == "int" and not number.is_integer():
        msg = f"{s.label}: a whole number."
        raise SettingError(msg)
    # A percentage where a length also goes has nothing to do with its limits.
    high = MOST if percent and s.kind == "float_or_percent" else s.high
    low = 0.0 if percent and s.kind == "float_or_percent" else s.low
    if not low <= number <= high:
        msg = f"{s.label}: between {_plain(low)} and {_plain(high)}."
        raise SettingError(msg)
    return _plain(number) + ("%" if percent or s.kind == "percent" else "")


# What each slicer does not know, found by giving it every one: it puts
# another in its place without a word.
_PATTERNS = (
    "bottom_surface_pattern",
    "internal_solid_infill_pattern",
    "ironing_pattern",
    "support_ironing_pattern",
    "top_surface_pattern",
)
_ORCA_ONLY = {
    "ensure_vertical_shell_thickness": {
        "none",
        "ensure_critical_only",
        "ensure_moderate",
        "ensure_all",
    },
    "seam_position": {"aligned_back"},
    "sparse_infill_pattern": {
        "rectilinear",
        "lateral-honeycomb",
        "lateral-lattice",
        "quartercubic",
        "tpmsd",
        "tpmsfk",
    },
    "support_style": {"organic"},
    **{key: {"rectilinear"} for key in _PATTERNS},
}
_BAMBU_ONLY = {
    "draft_shield": {"limited"},
    "ensure_vertical_shell_thickness": {"disabled", "partial", "enabled"},
    "sparse_infill_pattern": {"zig-zag", "2dlattice"},
    "support_style": {"tree_organic"},
    **{key: {"zig-zag"} for key in _PATTERNS},
}
_UNKNOWN = {"bambu-studio": _ORCA_ONLY, "snapmaker-orca": _BAMBU_ONLY}


def choices(family: str, s: Setting) -> tuple[tuple[str, str], ...]:
    """A setting's choices in one slicer."""
    without = _UNKNOWN.get(family, {}).get(s.key, set())
    return tuple(c for c in s.choices if c[0] not in without)


def fit(family: str, key: str, value: object) -> str | None:
    """A file's value as one slicer takes it; None when it cannot be used.

    The slicers call some of the same choices differently.
    """
    s = SETTINGS.get(key)
    if s is None:
        return None
    text = one(value).strip()
    if s.kind == "choice":
        here = choices(family, s)
        label = next((name for c, name in s.choices if c == text), None)
        return next((c for c, _ in here if c == text), None) or next(
            (c for c, name in here if name == label), None
        )
    try:
        return clean(key, text)
    except SettingError:
        return None


def describe(key: str, value: str) -> str:
    """A value as it is read: a choice's name, a number with its unit."""
    s = SETTINGS.get(key)
    if s is None:
        return value
    if s.kind == "bool":
        return "On" if value == "1" else "Off"
    if s.kind == "choice":
        return next((name for c, name in s.choices if c == value), value)
    unit = (s.unit or "").removesuffix(" or %")
    return value if not unit or value.endswith("%") else f"{value} {unit}"


def clean_all(family: str, changes: dict[str, str]) -> dict[str, str]:
    """Every change, checked; in one order, so equal ones look equal."""
    out: dict[str, str] = {}
    for key in sorted(changes):
        value = clean(key, changes[key])
        s = SETTINGS[key]
        if s.kind == "choice" and value not in {c for c, _ in choices(family, s)}:
            msg = f"{s.label}: this slicer has no {describe(key, value)!r}."
            raise SettingError(msg)
        out[key] = value
    return out


def same(a: object, b: object) -> bool:
    """Whether two values are one, however they are written."""
    x, y = one(a).strip(), one(b).strip()
    if x == y:
        return True
    try:
        return x.endswith("%") == y.endswith("%") and math.isclose(
            float(x.removesuffix("%")), float(y.removesuffix("%")), abs_tol=1e-6
        )
    except ValueError:
        return False


def apply(process: dict[str, Any], changes: dict[str, str]) -> dict[str, Any]:
    """A process with the changes made, each in the shape it already had."""
    out = dict(process)
    for key, value in changes.items():
        old = out.get(key)
        out[key] = [value] * len(old) if isinstance(old, list) and old else value
    return out


# --------------------------------------------------------------------------
# What a slicer uses for what no preset says.
# --------------------------------------------------------------------------

DEFAULTS_NAME = "piezario-process.json"


def defaults(root: Path) -> dict[str, str] | None:
    """An installed version's own values, by setting; None before it is tested.

    A setting it does not have is not among them.
    """
    try:
        data = json.loads((root / DEFAULTS_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def learn(root: Path, used: dict[str, Any], given: dict[str, Any]) -> None:
    """Keep the values a slicer used, from the settings of a finished slice.

    Those a preset ``given`` it says are not its own, and only stand in
    until a slice without them comes by.
    """
    known = defaults(root)
    if known is None:
        known = {k: one(used[k]) for k in SETTINGS if k in used}
        new = known
    else:
        new = known | {
            k: one(used[k]) for k in SETTINGS if k in used and k not in given
        }
        if new == known:
            return
    path = root / DEFAULTS_NAME
    tmp = root / f"{DEFAULTS_NAME}.{uuid.uuid4().hex}"
    tmp.write_text(json.dumps(new, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(path)
