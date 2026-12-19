# HMI safety fix

83722b2^ (8c91db8): Docs: chapter 15 (the watch, with the decisions to review),… → 83722b2: HMI: fix the two flaws the simulator found

**Verdict: compatible.** Nothing a parent, a view or an adapter relies on changed.
Replaying 6 script(s) on both versions: 2 script(s) behave differently: offline (first at input 12), replug (first at input 10).

### Machine

**Interface**

- The view contract gains /state/EStop, /state/LinkLost and /state/FaultStop. _(compatible)_

**Behaviour**

- State Stopped now holds EStop, LinkLost and FaultStop (it was atomic).
- State EStop added in Stopped.
- State LinkLost added in Stopped.
- State FaultStop added in Stopped.
- Connected Device.disconnected: actions raise safety.stop → raise safety.linkLost.
- Fault entry: actions raise safety.stop → raise safety.fault.
- Normal Device.estop now goes to EStop (it went to Stopped).
- Transition Normal safety.linkLost → LinkLost added.
- Transition Normal safety.fault → FaultStop added.
- Transition EStop Device.estopReleased [in Fault] → FaultStop added.
- Transition EStop Device.estopReleased [in Disconnected] → LinkLost added.
- Transition EStop Device.estopReleased → Normal added.
- Transition LinkLost Device.connected → Normal added.
- Transition LinkLost Device.estop → EStop added.
- Transition FaultStop Device.cleared → Normal added.
- Transition FaultStop Device.estop → EStop added.
- Offline Net.online [hasOutbox]: actions ▸ Backend.upload, clearOutbox → ▸ Backend.upload, clearOutbox, ▸ Storage.persist.
- Transition Normal safety.stop → Stopped removed.
- Transition Stopped Device.estopReleased [not in Fault] → Normal removed.
- Transition Stopped Device.cleared → Normal removed.

**Structure**

- Event safety.stop split into safety.linkLost and safety.fault.
- Internal event safety.linkLost added (from the split of safety.stop).
- Internal event safety.fault added (from the split of safety.stop).

**Evidence**

- Script replug added.
- Golden trace estop changed.
- Golden trace estop-early changed.
- Golden trace fault changed.
- Golden trace offline changed.
- Golden trace replug added.
