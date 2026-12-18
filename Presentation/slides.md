---
theme: default
colorSchema: light
background: "#ffffff"
title: Achilles tendon vibration & balance under forward perturbations
info: |
  Collab Apolline de Vaulchier – Océane Dubois
class: text-center
transition: slide-left
---

# Can an Achilles tendon proprioceptive illusion assist balance?

Repeated forward whole-body perturbations, assistance, and adaptation once it is removed

<div class="pt-10 opacity-80">
Apolline de Vaulchier · Océane Dubois
</div>

---

# Research question

<div class="rq mt-6">
  <div class="hd q">Questions</div>
  <div></div>
  <div class="hd h">Hypotheses</div>

  <div class="card q">
    <span class="tag">Q1</span>
    <div>What is the effect of an <b>Achilles tendon vibration-induced proprioceptive illusion</b> on a mediolateral CoM target-reaching task under repeated <b>forward whole-body perturbations</b>?</div>
  </div>
  <div class="arrow">→</div>
  <div class="card h">
    <span class="tag">H1</span>
    <div>The vibration-induced illusion <b>assists postural compensation</b>: less destabilization, less reliance on active safety-control strategies</div>
  </div>

  <div class="card q">
    <span class="tag">Q2</span>
    <div>Is this effect <b>retained</b> once the vibration is removed?</div>
  </div>
  <div class="arrow">→</div>
  <div class="card h">
    <span class="tag">H2</span>
    <div>After the assistance is removed, the vibration group <b>readapts faster</b> to unassisted perturbations than the perturbation-only group</div>
  </div>
</div>

<style>
.rq { display: grid; grid-template-columns: 1fr 2.5rem 1fr; gap: 1rem 0.75rem; align-items: stretch; }
.rq .hd { font-size: 0.8rem; font-weight: 700; letter-spacing: 0.12em; text-transform: uppercase; padding-left: 0.25rem; }
.rq .hd.q { color: #3d7cc0; }
.rq .hd.h { color: #d0602a; }
.rq .card { display: flex; gap: 1rem; align-items: center; padding: 1.1rem 1.25rem;
  border-radius: 0.75rem; line-height: 1.45; font-size: 1.02rem;
  box-shadow: 0 2px 10px rgba(0,0,0,0.06); }
.rq .card.q { background: #eef5fc; border-left: 5px solid #5b9bd5; }
.rq .card.h { background: #fdf1e9; border-left: 5px solid #e8743b; }
.rq .card b { font-weight: 650; }
.rq .card.q b { color: #2e6aa8; }
.rq .card.h b { color: #c4561f; }
.rq .tag { flex: none; display: inline-flex; align-items: center; justify-content: center;
  width: 2.4rem; height: 2.4rem; border-radius: 9999px; color: white; font-weight: 700; font-size: 0.85rem; }
.rq .q .tag { background: #5b9bd5; }
.rq .h .tag { background: #e8743b; }
.rq .arrow { display: flex; align-items: center; justify-content: center; font-size: 1.6rem; color: #b8b8b8; }
</style>



---
layout: two-cols
layoutClass: gap-8
---

# Set-up

**Task**: mediolateral CoM reaching. The participant moves their CoM, shown as a cursor on the screen, between two targets.

Meanwhile, a pulley attached to a belt at CoM level pulls them **forward**, and vibrators on the Achilles tendons create the illusion.

<div class="mt-6 text-sm space-y-1">
  <div><span class="mk">1</span> Screen: visual feedback of the CoM and targets</div>
  <div><span class="mk">2</span> Belt at CoM level</div>
  <div><span class="mk">3</span> Motorized pulley & cable (forward pull)</div>
  <div><span class="mk">4</span> Vibrators on the Achilles tendons</div>
  <div><span class="mk">5</span> Force plate</div>
  <div><span class="mk">6</span> Motion capture camera</div>
</div>

::right::

<div class="relative w-full mx-auto mt-12">
  <img src="/images/PXL_20261217_134135296.jpg" class="w-full rounded" />
  <span class="mk absolute" style="left:33%;top:20%">1</span>
  <span class="mk absolute" style="left:52%;top:44%">2</span>
  <span class="mk absolute" style="left:38%;top:70%">3</span>
  <span class="mk absolute" style="left:72%;top:85%">4</span>
  <span class="mk absolute" style="left:76%;top:92%">5</span>
  <span class="mk absolute" style="left:76%;top:11%">6</span>
</div>

<style>
.mk {
  display: inline-flex; align-items: center; justify-content: center;
  width: 1.5rem; height: 1.5rem; margin-right: 0.4rem;
  border-radius: 9999px; background: #e8743b; color: white;
  font-weight: 700; font-size: 0.8rem; border: 2px solid white;
}
</style>

---

# The task

<div>
  <video src="/images/PXL_20261217_134137922.mp4" class="h-104 mx-auto mt-4 rounded" autoplay loop muted playsinline></video>
</div>

---

# Technical aspects

<div>
  <img src="/images/technical.svg" class="h-108 mx-auto mt-2" />
</div>

<!-- Source: diagrams/technical.tex
     Rebuild: cd diagrams && pdflatex technical.tex && pdftocairo -svg technical.pdf tmp.svg && mv tmp.svg ../public/images/technical.svg
     (write to tmp then mv: the dev server can cache a half-written SVG as empty) -->

---

# Protocol

<div class="proto mt-4">
  <div class="row"><div class="grp">G1</div>
    <div class="blk none" style="flex:1">No perturbation<br>50 trials</div>
    <div class="blk pert" style="flex:4">Perturbation only (Vibrators attached but off) <br>200 trials</div>
    <div class="blk after" style="flex:1">No perturbation<br>50 trials</div>
    <div class="blk brk" style="flex:0.9">Break<br>10 min</div>
    <div class="blk pert" style="flex:2">Perturbation only<br>100 trials</div>
    <div class="blk after" style="flex:1">No perturbation<br>50 trials</div>
  </div>
  <div class="row"><div class="grp">G2</div>
    <div class="blk none" style="flex:1">No perturbation<br>50 trials</div>
    <div class="blk achil" style="flex:4">Perturbation + Achilles tendon vibration<br>200 trials</div>
    <div class="blk after" style="flex:1">No perturbation<br>50 trials</div>
    <div class="blk brk" style="flex:0.9">Break<br>10 min</div>
    <div class="blk pert" style="flex:2">Perturbation only<br>100 trials</div>
    <div class="blk after" style="flex:1">No perturbation<br>50 trials</div>
  </div>
  <div class="row"><div class="grp">G3</div>
    <div class="blk none" style="flex:1">No perturbation<br>50 trials</div>
    <div class="blk thigh" style="flex:4">Perturbation + Thigh vibration<br>200 trials</div>
    <div class="blk after" style="flex:1">No perturbation<br>50 trials</div>
    <div class="blk brk" style="flex:0.9">Break<br>10 min</div>
    <div class="blk pert" style="flex:2">Perturbation only<br>100 trials</div>
    <div class="blk after" style="flex:1">No perturbation<br>50 trials</div>
  </div>
</div>

<style>
.proto .row { display: flex; gap: 4px; align-items: stretch; margin-bottom: 6px; }
.proto .grp { width: 2.2rem; font-weight: 700; display: flex; align-items: center; }
.proto .blk { font-size: 0.68rem; line-height: 1.15; text-align: center; padding: 6px 2px;
  border-radius: 3px; display: flex; align-items: center; justify-content: center; }
.proto .none  { border: 1.5px solid #5b9bd5; }
.proto .after { border: 1.5px solid #5cb85c; }
.proto .pert  { background: #fdefc8; }
.proto .achil { background: #f9a95b; }
.proto .thigh { background: #f6a5a5; }
.proto .brk   { background: #c8c8c8; }
</style>

<!-- <div class="grid grid-cols-2 gap-10 mt-8">
<div>

- **3 groups**, 15 participants each (asymptomatic)
  - G1: perturbation only (+ vibrators attached)
  - G2: perturbation + **Achilles tendon** vibration
  - G3: perturbation + **Thigh** vibration (control site)

</div>
<div>

- Baseline → 200 trials with the group's condition → after-effects
- 10 min seated break → 100 **perturbation-only** trials to test retention
- Outcomes: CoP shift, CoM kinematics, overshoot, response time, EMG

</div>
</div> -->

---

# Tested protocol

<div class="proto mt-4">
  <div class="row"><div class="grp">Pert.<br>only</div>
    <div class="blk none" style="flex:1">No perturbation<br>20 trials</div>
    <div class="blk pert" style="flex:4">Perturbation only<br>80 trials</div>
    <div class="blk after" style="flex:1">No perturbation<br>20 trials</div>
    <div class="blk skip" style="flex:3.9">not tested</div>
  </div>
  <div class="row"><div class="grp">Pert.<br>+ vib.</div>
    <div class="blk none" style="flex:1">No perturbation<br>20 trials</div>
    <div class="blk achil" style="flex:4">Perturbation + Achilles tendon vibration<br>80 trials</div>
    <div class="blk after" style="flex:1">No perturbation<br>20 trials</div>
    <div class="blk brk" style="flex:0.9">Break<br>10 min</div>
    <div class="blk pert" style="flex:2">Perturbation only<br>40 trials</div>
    <div class="blk after" style="flex:1">No perturbation<br>20 trials</div>
  </div>
</div>

<style>
.proto .row { display: flex; gap: 4px; align-items: stretch; margin-bottom: 6px; }
.proto .grp { width: 3.2rem; font-weight: 700; font-size: 0.8rem; line-height: 1.1; display: flex; align-items: center; }
.proto .blk { font-size: 0.68rem; line-height: 1.15; text-align: center; padding: 6px 2px;
  border-radius: 3px; display: flex; align-items: center; justify-content: center; }
.proto .none  { border: 1.5px solid #5b9bd5; }
.proto .after { border: 1.5px solid #5cb85c; }
.proto .pert  { background: #fdefc8; }
.proto .achil { background: #f9a95b; }
.proto .brk   { background: #c8c8c8; }
.proto .skip  { border: 1.5px dashed #bbb; color: #999; font-style: italic; }
</style>

<!-- <div class="grid grid-cols-2 gap-10 mt-8">
<div>

- **Perturbation only**: first experimental block only, up to the break
  - Baseline (20) → 80 perturbation trials → washout (20)

</div>
<div>

- **Perturbation + Achilles tendon vibration**: full protocol
- **1 participant** did both conditions, with a **3 min** break between them

</div>
</div> -->

---
layout: center
class: text-center
---

# Preliminary results

---

# Preliminary results: CoM trajectories per block

<div class="text-sm opacity-70 -mt-2 mb-1">Top row of each plot: without vibration · bottom row: with vibration</div>

<div class="text-sm font-bold">Participant 1</div>
<img src="/images/results/P1_comparison_blocks_com.png" class="h-48 mx-auto" />
<div class="text-sm font-bold mt-1">Participant 2</div>
<img src="/images/results/P2_comparison_blocks_com.png" class="h-48 mx-auto" />


---

# Metrics 

- Vertical position of the ending point
- Maximum forward displacement
- Maximum backward displacement 
- Area between a straight line and the CoM curve 
- Movement time: from movement onset to target entry

<div class="mt-4">
  <img src="/images/metrics.svg" class="h-68 mx-auto" />
</div>

<!-- Source: diagrams/metrics.py — rebuild: python3 diagrams/metrics.py -->

---


# Average of 4 participants 

2 naive and 2 non-naive

<div class="mt-4">
  <img src="/images/results/mean_com_trajectory.png" class="w-full" />
</div>

<!-- Source: PreliminaryData/Average_4_participants/mean_com_trajectory.png (copied) -->

---

# Average of 4 participants: metrics per block

<div class="mt-4 relative">
  <img src="/images/results/metrics_per_block_4p.png" class="w-full" />
  <!-- white masks over plots 2-4 (below the title, above the legend), removed one per click -->
  <div v-click.hide="1" class="absolute bg-white" style="left:24.7%;width:25.1%;top:11.7%;height:79%"></div>
  <div v-click.hide="2" class="absolute bg-white" style="left:49.8%;width:25.1%;top:11.7%;height:79%"></div>
  <div v-click.hide="3" class="absolute bg-white" style="left:74.9%;width:25.1%;top:11.7%;height:79%"></div>
</div>

<!-- Source: PreliminaryData/Average_4_participants/metrics_per_block.png (copied) -->
