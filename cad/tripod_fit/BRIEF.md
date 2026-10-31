# Webcam tripod screw fit samples

Make two custom, hand-turned printed screw gauges for the central socket on the
NexiGo N60 webcam. NexiGo confirms a 1/4-inch tripod interface; 20 TPI is the
standard tripod-thread inference, to be checked physically. The photo does not
establish pitch or socket depth. This is a fit experiment, not a certified fastener.

- Millimetres, XY bed, +Z screw axis; head bottom Z=0, bearing face Z=4.
- Right-hand 1/4-20 pitch: 1.27 mm, 60-degree flanks, flat crest P/8.
- A: 6.20 mm major diameter, one identifying dimple on the head.
- B: 6.05 mm major diameter, two identifying dimples; extra printing clearance.
- Nominal interface major diameter is 6.35 mm. The reductions are FDM trial
  allowances, applied radially; pitch is unchanged. No ASME fit class is claimed.
- Exposed stud 4 mm, including a 0.65 mm tapered lead-in. Socket depth is unknown.
- Thumbhead 20 mm maximum diameter by 4 mm thick, scalloped for grip.
- The gauges are separate single solids; a two-part layout is a review/print tray,
  with no functional assembly joints. It has 8 mm between heads.
- Primary artifacts: build123d generators and STEP; STL is the print derivative.

Check actual saved STEP for one closed valid solid per gauge, pitch and right-hand
progression from physical sections, 4 mm projection, 20 x 20 x 8 mm bounds, and
flat Z=0 bed. Compare STEP and STL dimensions; check watertight, positive STL.
Review opposed isometric and side snapshots of the actual CAD.

For the final camera mount, use a metal 1/4-20 tripod screw with length selected
for the printed bracket/washer stack and measured socket depth. These short
plastic gauges establish fit only and are not a qualified permanent attachment.

Catalog check: step.parts query `1/4-20 screw` returned ASME B18.3 cap screws,
including `asme_socket_head_cap_screw_1_4_20_l0p375in_simple`. These are longer,
different-head metal parts, so no catalog geometry is used for this custom gauge.

Sources:
- https://www.nexigo.com/pages/n60-technical-information
- https://www.nikonimgsupport.com/eu/BV_article?articleNo=000044686&configured=1&lang=en_GB
