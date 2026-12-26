// Shared by the offline exhibit viewers. Each viewer owns its Three.js camera and orbit controls.
function mountExhibitViewpoints({T, stage, canvas, read, onMove, render}) {
  const views = [['front', '正面', 0], ['side', '侧面', Math.PI / 2], ['back', '背面', Math.PI]];
  const rail = document.createElement('div');
  rail.className = 'exhibit-views';
  rail.setAttribute('role', 'group');
  rail.setAttribute('aria-label', '展品视点');
  rail.hidden = true;
  const style = document.createElement('style');
  style.textContent = `
    .exhibit-views {position:absolute;z-index:3;top:clamp(16px,4.8vh,42px);left:clamp(12px,2.6vw,38px);display:grid;gap:8px}
    .exhibit-views[hidden] {display:none!important}
    .exhibit-views button {display:block;min-height:44px;min-width:80px;padding:8px 19px;background:#fbf8f1;color:#4a382b;border:1px solid #b6a58e;border-radius:3px;line-height:1.25;font-size:15px;letter-spacing:.12em;cursor:pointer;transition:background .15s,color .15s,border-color .15s,transform .15s}
    .exhibit-views button[aria-pressed=true] {background:#513c2e;color:#fff9ec;border-color:#513c2e}
    @media(hover:hover){.exhibit-views button:hover {border-color:#79583d;transform:translateX(2px)}}
    .exhibit-views button:focus-visible {outline:2px solid #975630;outline-offset:2px}
    .exhibit-views button:active {transform:translateX(1px)}
    @media(max-width:600px){.exhibit-views {left:10px;top:14px;gap:6px}.exhibit-views button{min-width:52px;padding:6px 9px;font-size:13px}}
    @media(prefers-reduced-motion:reduce){.exhibit-views button{transition:none;transform:none}}
  `;
  document.head.append(style);
  stage.append(rail);
  const buttons = views.map(([id, label, turn]) => {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = label;
    button.dataset.viewpoint = id;
    button.setAttribute('aria-pressed', 'false');
    button.addEventListener('click', () => travel(id, turn));
    rail.append(button);
    return button;
  });

  let frame = 0, front, axis, lens, model;
  const worldY = new T.Vector3(0, 1, 0);
  function select(id) {
    for (const button of buttons) button.setAttribute('aria-pressed', String(button.dataset.viewpoint === id));
  }
  function cancel() {
    cancelAnimationFrame(frame);
    frame = 0;
    select(null);
  }
  function hide() {
    cancel();
    model = null;
    rail.hidden = true;
  }
  function ready() {
    const current = read();
    if (!current) { hide(); return; }
    cancel();
    model = current.box;
    axis = current.camera.up.clone().normalize();
    front = current.front ? new T.Vector3(...current.front) :
      current.camera.position.clone().sub(current.orbit.target);
    front.normalize();
    lens = current.camera.fov;
    const direction = current.camera.position.clone().sub(current.orbit.target).normalize();
    if (direction.dot(front) > .9999) select('front');
    rail.hidden = false;
  }

  // Fit the actual silhouette at each angle, including long, asymmetric pieces.
  function frameFor(state, direction) {
    const {box, camera, radius, fitPoints} = state;
    const target = box.getCenter(new T.Vector3());
    const right = new T.Vector3().crossVectors(axis, direction).normalize();
    const up = new T.Vector3().crossVectors(direction, right);
    const tanY = Math.tan(T.MathUtils.degToRad(lens) / 2) / 1.18, tanX = tanY * camera.aspect;
    let left = -Infinity, rightEdge = Infinity, bottom = -Infinity, top = Infinity;
    const v = new T.Vector3();
    for (const point of fitPoints.length ? fitPoints : [box.min, box.max]) {
      v.subVectors(point, target);
      const z = v.dot(direction), x = v.dot(right), y = v.dot(up);
      left = Math.max(left, x + tanX * z);
      rightEdge = Math.min(rightEdge, x - tanX * z);
      bottom = Math.max(bottom, y + tanY * z);
      top = Math.min(top, y - tanY * z);
    }
    const distance = Math.max(radius, (left - rightEdge) / (2 * tanX), (bottom - top) / (2 * tanY));
    target.addScaledVector(right, (left + rightEdge) / 2).addScaledVector(up, (bottom + top) / 2);
    return {target, distance};
  }
  function travel(id, turn) {
    const state = read();
    if (!state || state.box !== model) { hide(); return; }
    cancel();
    onMove();
    select(id);
    const {camera, orbit} = state;
    const direction = front.clone().applyAxisAngle(axis, turn);
    const destination = frameFor(state, direction);
    const startTarget = orbit.target.clone(), startLens = camera.fov;
    const offset = camera.position.clone().sub(startTarget);
    const basis = new T.Quaternion().setFromUnitVectors(axis, worldY);
    const inverse = basis.clone().invert();
    const start = new T.Spherical().setFromVector3(offset.applyQuaternion(basis));
    const end = new T.Spherical().setFromVector3(direction.applyQuaternion(basis));
    const delta = end.theta - start.theta;
    const arc = Math.atan2(Math.sin(delta), Math.cos(delta));
    const startUp = camera.up.clone().normalize();
    const roll = new T.Quaternion().setFromUnitVectors(startUp, axis);
    const identity = new T.Quaternion(), partialRoll = new T.Quaternion();
    const tilted = startUp.dot(axis) < .999999;
    const position = new T.Vector3(), spherical = new T.Spherical();
    const duration = 640 + 290 * Math.abs(arc) / Math.PI;
    const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
    const started = performance.now();
    function tick(now) {
      if (model !== state.box || canvas.hidden) { hide(); return; }
      const t = reducedMotion ? 1 : Math.min(1, (now - started) / duration);
      const s = t * t * (3 - 2 * t);
      const distance = Math.exp(T.MathUtils.lerp(Math.log(Math.max(start.radius, 1e-8)), Math.log(destination.distance), s));
      spherical.set(distance, T.MathUtils.lerp(start.phi, end.phi, s), start.theta + arc * s);
      orbit.target.lerpVectors(startTarget, destination.target, s);
      camera.position.copy(position.setFromSpherical(spherical).applyQuaternion(inverse)).add(orbit.target);
      if (tilted) {
        camera.up.copy(startUp).applyQuaternion(partialRoll.slerpQuaternions(identity, roll, s));
        if (orbit._quat && orbit._quatInverse) {
          orbit._quat.setFromUnitVectors(camera.up, worldY);
          orbit._quatInverse.copy(orbit._quat).invert();
        }
      }
      camera.fov = T.MathUtils.lerp(startLens, lens, s);
      camera.updateProjectionMatrix();
      if (!orbit.update()) render?.();
      frame = t < 1 ? requestAnimationFrame(tick) : 0;
    }
    if (reducedMotion) tick(started);
    else frame = requestAnimationFrame(tick);
  }

  canvas.addEventListener('pointerdown', cancel, true);
  canvas.addEventListener('wheel', cancel, {capture:true, passive:true});
  canvas.addEventListener('keydown', event => {
    if (event.key.startsWith('Arrow') || ['+', '-', '=', '_', 'Home'].includes(event.key)) cancel();
  }, true);
  for (const id of ['plus', 'minus', 'reset']) {
    document.getElementById(id)?.addEventListener('click', () => {
      cancel();
      if (id === 'reset' && !rail.hidden) select('front');
    }, true);
  }
  window.addEventListener('pagehide', () => { if (frame) cancel(); });
  return {ready, hide};
}
