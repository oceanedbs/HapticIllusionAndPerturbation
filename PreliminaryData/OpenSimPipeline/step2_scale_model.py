#!/usr/bin/env python3
"""
Step 2 - Scale the generic Rajagopal model to the participant (OpenSim ScaleTool).

Usage:
    python step2_scale_model.py <session>

1. Prepares the generic model: arm/hand/mtp coordinates locked (no markers);
   with the reduced marker set (16 Dec sessions) lumbar and subtalar are
   locked too.
2. Measurement-based scaling from the static trial (static.trc, step 1):
   marker pairs of pipeline_config.SCALE_MEASUREMENTS that exist in the data.
3. Marker placement: static IK, then the model markers are moved onto the
   experimental ones.
4. The scaled model gets the IK coordinate locks (subtalar unlocked with the
   full marker set, as in the WholeBodySim pipeline).

Check in the output: scale factors (scale_factors.xml, printed below), the
distance each marker was moved by the marker placer, and open <session>_scaled.osim + static.trc in the
OpenSim GUI if anything looks odd.

Outputs (<session>/OpenSim/):
    scale_setup.xml, <session>_scaled.osim, scale_factors.xml,
    static_pose.mot, scale_info.json
"""

import argparse
import json

import numpy as np

import osim_utils as U
import pipeline_config as cfg


def participant(session):
    scfg = cfg.session_cfg(session)
    p = json.load(open(cfg.session_dir(session) / "calibration_config.json"))["participant"]
    mass = scfg["mass_kg"] or p["weight"]
    height = scfg["height_m"] or p["height"]
    return float(mass), float(height), p


def array_str(values):
    import opensim as osim
    a = osim.ArrayStr()
    for v in values:
        a.append(v)
    return a


def array_double(values):
    import opensim as osim
    a = osim.ArrayDouble()
    for v in values:
        a.append(float(v))
    return a


def prepare_generic(osim, preset, path):
    model = osim.Model(str(cfg.GENERIC_MODEL))
    cs = model.getCoordinateSet()
    locks = cfg.LOCKED_COORDS + (cfg.LOCKED_COORDS_REDUCED if preset == "reduced" else [])
    for name in locks:
        if cs.contains(name):
            cs.get(name).set_locked(True)
    model.printToXML(str(path))
    return locks


def finalize_model(osim, path, preset):
    """Coordinate locks used by IK."""
    model = osim.Model(str(path))
    cs = model.getCoordinateSet()
    if preset == "full":
        for name in cfg.UNLOCK_COORDS_FULL:
            # kept clamped to its range: unclamped it spins freely (poorly
            # observable from the foot markers)
            cs.get(name).set_locked(False)
            cs.get(name).set_clamped(True)
    model.finalizeConnections()
    model.printToXML(str(path))


def main(session):
    osim = U.quiet_opensim()
    odir = cfg.out_dir(session)
    static = odir / "static.trc"
    if not static.exists():
        raise FileNotFoundError(f"{static} not found: run step 1 first")
    _, time, names, xyz = U.read_trc(static)
    preset = U.marker_preset(names)
    mass, height, p = participant(session)
    t0, t1 = float(time[0]), float(time[-1])
    print(f"{session}: {p.get('name', '?')} (id {p.get('id', '?')}), {mass} kg, {height} m; "
          f"{len(names)} markers -> '{preset}' set; static {t0:.2f}-{t1:.2f} s")

    generic = odir / "generic_prepared.osim"
    locks = prepare_generic(osim, preset, generic)
    scaled = odir / f"{session}_scaled.osim"

    tool = osim.ScaleTool()
    tool.setName(f"{session}_scaled")
    tool.setSubjectMass(mass)
    tool.setSubjectHeight(1000 * height)
    gmm = tool.getGenericModelMaker()
    gmm.setModelFileName(generic.name)

    ms = tool.getModelScaler()
    ms.setApply(True)
    ms.setScalingOrder(array_str(["measurements"]))
    ms.setMarkerFileName(static.name)
    ms.setTimeRange(array_double([t0, t1]))
    ms.setPreserveMassDist(True)
    ms.setOutputModelFileName(scaled.name)
    ms.setOutputScaleFileName("scale_factors.xml")
    used = {}
    for mname, (pairs, bodies) in cfg.SCALE_MEASUREMENTS[preset].items():
        pairs = [pr for pr in pairs if pr[0] in names and pr[1] in names]
        if not pairs:
            raise RuntimeError(f"measurement '{mname}': none of its marker pairs is in static.trc")
        meas = osim.Measurement()
        meas.setName(mname)
        meas.setApply(True)
        for a, b in pairs:
            meas.getMarkerPairSet().cloneAndAppend(osim.MarkerPair(a, b))
        for body in bodies:
            bs = osim.BodyScale()
            bs.setName(body)
            bs.setAxisNames(array_str(["X", "Y", "Z"]))
            meas.getBodyScaleSet().cloneAndAppend(bs)
        ms.addMeasurement(meas)
        used[mname] = pairs

    mp = tool.getMarkerPlacer()
    mp.setApply(True)
    mp.setStaticPoseFileName(static.name)
    mp.setTimeRange(array_double([t0, t1]))
    mp.setOutputModelFileName(scaled.name)
    mp.setOutputMotionFileName("static_pose.mot")
    mp.setMaxMarkerMovement(-1)
    tasks = mp.getIKTaskSet()
    for n in names:
        t = osim.IKMarkerTask()
        t.setName(n)
        t.setApply(n not in cfg.PLACER_IGNORE)
        t.setWeight(float(cfg.IK_WEIGHTS.get(n, cfg.DEFAULT_IK_WEIGHT)))
        tasks.cloneAndAppend(t)

    # OpenSim resolves file names relative to the setup file; absolute paths
    # are mangled when they contain spaces ("Collab Apolline"), so every file
    # is given by name and lives in <session>/OpenSim/.
    setup = odir / "scale_setup.xml"
    tool.printToXML(str(setup))
    with U.cwd(odir):
        ok = osim.ScaleTool(setup.name).run()
    if not ok or not scaled.exists():
        raise RuntimeError("ScaleTool failed, see the OpenSim messages above")
    finalize_model(osim, scaled, preset)

    # report scale factors and static fit
    model = osim.Model(str(scaled))
    model.initSystem()
    factors = {}
    ss = osim.ScaleSet(str(odir / "scale_factors.xml"))
    for i in range(ss.getSize()):
        s = ss.get(i)
        factors[s.getSegmentName()] = [round(v, 3) for v in np.array(s.getScaleFactors().to_numpy())]
    print("scale factors:", {k: v[0] for k, v in factors.items()
                             if not k.endswith("_offset") and k != "ground"})
    moved = {k: v for k, v in marker_displacements(osim, generic, scaled, odir / "scale_factors.xml").items()
             if k in names}
    print("marker placement, distance moved (mm): " + ", ".join(
        f"{k} {v:.0f}" for k, v in sorted(moved.items(), key=lambda kv: -kv[1])))
    json.dump(dict(session=session, mass_kg=mass, height_m=height, marker_preset=preset,
                   static_time=[t0, t1], measurements=used, locked_coordinates=locks,
                   scale_factors=factors, marker_moved_by_placer_mm=moved),
              open(odir / "scale_info.json", "w"), indent=2)
    print(f"scaled model -> {scaled}")


def marker_displacements(osim, generic_path, scaled_path, scale_file):
    """Distance (mm) each marker was moved by the marker placer, from its
    position in the scaled generic model. Large values on bony landmarks
    (pelvis, malleoli, feet) point to a labelling or scaling problem; wand
    markers (thigh, tibia) are expected to move more."""
    gen = osim.Model(str(generic_path))
    fin = osim.Model(str(scaled_path))
    ss = osim.ScaleSet(str(scale_file))
    factors = {ss.get(i).getSegmentName(): np.array(ss.get(i).getScaleFactors().to_numpy())
               for i in range(ss.getSize())}
    out = {}
    gms, fms = gen.getMarkerSet(), fin.getMarkerSet()
    for i in range(fms.getSize()):
        m = fms.get(i)
        if not gms.contains(m.getName()):
            continue
        g = gms.get(m.getName())
        body = g.getParentFrameName().split("/")[-1]
        gl = np.array(g.get_location().to_numpy()) * factors.get(body, np.ones(3))
        fl = np.array(m.get_location().to_numpy())
        out[m.getName()] = round(1000 * float(np.linalg.norm(fl - gl)), 1)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("session")
    main(ap.parse_args().session)
