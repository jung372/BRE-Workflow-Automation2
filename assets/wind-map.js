(function (root) {
  'use strict';
  const PREFIX = 'data/wind-map/';
  const BOUNDARY_URL = 'assets/wind-map-korea.svg?v=2';
  const SCOPES = { valid: '확인된 유효 EBL', review: '유효성 확인 중', approved_pending: '가결 · 허가일 미확인', cancelled: '취소·승계 종료', all: '전체 상태' };
  const COVERAGE = { complete: '관할 전체 확인', central_only: '3 MW 초과 대장 중심', partial: '일부 자료 확인', not_collected: '자료 미확보' };
  const TYPES = { construction_plan: '공사계획인가', environment: '환경영향평가', development: '개발행위허가', construction: '착공', inspection: '사용전검사', completion: '준공' };
  // Extents in the coordinate system of wind-map-korea.svg.
  const PROVINCE_EXTENTS = [
    ['서울', 220, 123, 253, 147, '서울특별시'], ['부산', 393, 352, 413, 374, '부산광역시'],
    ['대구', 355, 282, 378, 305, '대구광역시'], ['인천', 185, 135, 221, 153, '인천광역시'],
    ['광주', 223, 354, 237, 363, '광주광역시'], ['대전', 255, 237, 276, 261, '대전광역시'],
    ['울산', 396, 313, 434, 348, '울산광역시'], ['세종', 242, 217, 266, 241, '세종특별자치시'],
    ['경기', 46, 73, 303, 199, '경기도'], ['강원', 234, 33, 435, 225, '강원특별자치도'],
    ['충북', 254, 167, 369, 285, '충청북도'], ['충남', 167, 182, 287, 285, '충청남도'],
    ['전북', 177, 270, 310, 351, '전북특별자치도'], ['전남', 84, 334, 302, 472, '전라남도'],
    ['경북', 300, 136, 551, 327, '경상북도'], ['경남', 286, 293, 419, 415, '경상남도'],
    ['제주', 170, 514, 233, 549, '제주특별자치도'],
  ];
  const MAP_VIEW_KEYS = ['mapZoom', 'mapX', 'mapY', 'mapProvince'];
  const STATES = { unknown: '공개자료 미확인', not_applied: '신청 전', applied: '신청', reviewing: '협의 중', conditional: '조건부 의결', approved: '허가·인가', planned: '예정', notice_received: '착공계 접수', not_started: '미착공 확인', in_progress: '공사 중 확인', completed: '완료 확인', passed: '합격', failed: '불합격', conflict: '자료 상충' };
  const EVENT_NAMES = { grant: '신규 허가', capacity_change: '용량 변경', registry_observation: '대장 확인', extend: '준비기간 연장', rename: '명칭 변경', transfer: '양수도', cancel: '허가취소', split_close: '분할 승계', merge_close: '통합 승계', succession_close: '전부 양도에 따른 승계 종료', approved_pending: '가결', business_commenced: '사업개시', validity_confirmed: '유효성 확인' };
  const idOK = value => typeof value === 'string' && /^[A-Za-z0-9_-]{1,100}$/.test(value);
  function readFilters(params = new URLSearchParams()) {
    const number = (key, fallback, min, max) => {
      const raw = params.get(key), value = Number(raw);
      return raw !== null && raw !== '' && Number.isFinite(value) && value >= min && value <= max ? value : fallback;
    };
    const view = params.get('view') === 'large' ? 'large' : undefined;
    const mapZoom = number('mapZoom', 1, 1, 8);
    const mapProvince = params.get('mapProvince');
    return { region: idOK(params.get('region')) ? params.get('region') : 'KR',
      scope: Object.hasOwn(SCOPES, params.get('scope')) ? params.get('scope') : 'all',
      q: (params.get('q') || '').slice(0, 120), lat: number('lat', 36.1, 32, 40),
      lng: number('lng', 127.8, 124, 132), level: Math.round(number('level', 12, 1, 14)),
      ...(mapZoom > 1 ? { mapZoom, mapX: number('mapX', 325, 0, 650), mapY: number('mapY', 305, 0, 610) } : {}),
      ...(mapZoom > 1 && PROVINCE_EXTENTS.some(([name]) => name === mapProvince) ? { mapProvince } : {}),
      ...(view ? { view } : {}) };
  }
  function buildHash(filters, projectId) {
    const p = new URLSearchParams();
    for (const key of ['region', 'scope', 'q', 'lat', 'lng', 'level', ...MAP_VIEW_KEYS]) if (filters[key] !== undefined && filters[key] !== '') p.set(key, filters[key]);
    if (filters.view === 'large') p.set('view', 'large');
    return '#/wind-map' + (projectId && idOK(projectId) ? '/project/' + projectId : '') + '?' + p.toString();
  }
  function mw(watts) {
    return watts === null || watts === undefined ? '미확인' : (watts / 1000000).toLocaleString('ko-KR', { maximumFractionDigits: 3 }) + ' MW';
  }
  function dateLabel(value) {
    if (!value || value.precision === 'unknown') return '일자 미확인';
    const { start, end, precision, estimated } = value;
    let label = precision === 'month' ? start.slice(0, 4) + '년 ' + Number(start.slice(5, 7)) + '월' :
      precision === 'year' ? start.slice(0, 4) + '년' :
      precision === 'range' ? start + ' ~ ' + end :
      precision === 'before' ? end + ' 이전' : precision === 'after' ? start + ' 이후' : start;
    return label + (estimated ? ' 추정' : '');
  }
  function sourceURL(value) {
    try {
      const u = new URL(value);
      return u.protocol === 'https:' && !u.username && !u.password && !/(token|password|secret|api_?key)=/i.test(u.search) ? u.href : null;
    } catch (_) { return null; }
  }
  function below(region, ancestor, regions) {
    const seen = new Set();
    while (region && !seen.has(region)) {
      if (region === ancestor) return true;
      seen.add(region); region = regions.find(r => r.id === region)?.parent_id;
    }
    return false;
  }
  function selectProjects(projects, filters, regions) {
    return projects.filter(p => p.permits.some(permit => (filters.scope === 'all' || permit.status === filters.scope) &&
      (filters.region === 'KR' || permit.allocations.some(a => below(a.region_id, filters.region, regions)))));
  }
  function searchProjects(projects, query) {
    const q = query.normalize('NFC').toLocaleLowerCase();
    return q ? projects.filter(p => [p.name, ...(p.aliases || [])].some(s => s.normalize('NFC').toLocaleLowerCase().includes(q))).slice(0, 30) : [];
  }
  function projectCapacity(project, filters, regions) {
    return project.permits.filter(p => filters.scope === 'all' || p.status === filters.scope)
      .reduce((sum, p) => sum + p.allocations.filter(a => below(a.region_id, filters.region, regions)).reduce((n, a) => n + a.capacity_w, 0), 0);
  }
  function descriptorOK(d) {
    return d && /^[a-f0-9]{24}$/.test(d.snapshot_id) && /^[a-f0-9]{64}$/.test(d.sha256) &&
      d.manifest === PREFIX + 'versions/' + d.snapshot_id + '/manifest.json';
  }
  function relativeOK(path) {
    return /^(regions|index)\.json$/.test(path) || /^projects\/[A-Za-z0-9_-]{1,100}\.json$/.test(path);
  }
  class UnpublishedSnapshot extends Error {}
  async function verifyBytes(bytes, expected, crypto = root.crypto) {
    if (!/^[a-f0-9]{64}$/.test(expected || '') || !crypto?.subtle) throw new Error('자료 검증 기능을 사용할 수 없습니다.');
    const actual = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)), b => b.toString(16).padStart(2, '0')).join('');
    if (actual !== expected) throw new Error('자료 해시가 일치하지 않습니다.');
  }
  function createLoader(fetcher = root.fetch?.bind(root), crypto = root.crypto) {
    let good = null, pointer = null;
    async function json(path, hash) {
      const abort = new AbortController(), timer = setTimeout(() => abort.abort(), 15000);
      try {
        const response = await fetcher(path, { cache: 'no-store', signal: abort.signal });
        if (path === PREFIX + 'current.json' && response.status === 404) {
          throw new UnpublishedSnapshot('공개 발전사업 자료가 아직 게시되지 않았습니다.');
        }
        if (!response.ok) throw new Error('검증된 자료를 아직 불러올 수 없습니다.');
        const bytes = new Uint8Array(await response.arrayBuffer());
        if (bytes.byteLength > 30000000) throw new Error('자료 크기를 확인해야 합니다.');
        if (hash) await verifyBytes(bytes, hash, crypto);
        const data = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes));
        if (!data || data.schema_version !== 1) throw new Error('자료 형식을 확인해야 합니다.');
        return data;
      } finally { clearTimeout(timer); }
    }
    async function version(d) {
      if (!descriptorOK(d)) throw new Error('자료 버전 경로가 올바르지 않습니다.');
      const manifest = await json(d.manifest, d.sha256);
      if (manifest.snapshot_id !== d.snapshot_id || typeof manifest.preview !== 'boolean' || !manifest.files ||
        !manifest.files['regions.json'] || !manifest.files['index.json'] ||
        Object.entries(manifest.files).some(([path, hash]) => !relativeOK(path) || !/^[a-f0-9]{64}$/.test(hash))) throw new Error('자료 목록을 확인해야 합니다.');
      const cache = new Map();
      const state = { descriptor: d, manifest, cache, stale: false };
      const [regions, index] = await Promise.all([part(state, 'regions.json'), part(state, 'index.json')]);
      if (!Array.isArray(regions.regions) || !Array.isArray(index.projects) ||
        Object.keys(SCOPES).some(scope => !Array.isArray(regions.totals?.[scope])) ||
        index.projects.some(p => !idOK(p.project_id) || !Array.isArray(p.permits)) ||
        regions.preview !== manifest.preview || regions.as_of !== manifest.as_of) throw new Error('지역·사업 목록을 확인해야 합니다.');
      for (const p of index.projects) if (!manifest.files['projects/' + p.project_id + '.json']) throw new Error('상세 자료가 누락되었습니다.');
      state.regions = regions; state.index = index;
      return state;
    }
    async function part(state, path) {
      if (!relativeOK(path) || !state.manifest.files[path]) throw new Error('등록되지 않은 자료입니다.');
      if (state.cache.has(path)) return state.cache.get(path);
      const value = await json(PREFIX + 'versions/' + state.descriptor.snapshot_id + '/' + path, state.manifest.files[path]);
      if (value.snapshot_id !== state.descriptor.snapshot_id) throw new Error('서로 다른 자료 버전입니다.');
      state.cache.set(path, value);
      return value;
    }
    async function load() {
      try {
        pointer = await json(PREFIX + 'current.json');
        try { good = await version(pointer.current); }
        catch (error) {
          if (!descriptorOK(pointer.previous)) throw error;
          good = await version(pointer.previous); good.stale = true;
        }
        return good;
      } catch (error) {
        if (good) { good.stale = true; return good; }
        throw error;
      }
    }
    async function detail(state, id) {
      if (!idOK(id) || !state.index.projects.some(p => p.project_id === id)) throw new Error('해당 사업을 찾을 수 없습니다.');
      try {
        const value = await part(state, 'projects/' + id + '.json');
        if (value.project_id !== id || !Array.isArray(value.sources) || !Array.isArray(value.milestones)) throw new Error('상세 자료를 확인해야 합니다.');
        return { state, detail: value };
      } catch (error) {
        if (!descriptorOK(pointer?.previous) || pointer.previous.snapshot_id === state.descriptor.snapshot_id) throw error;
        const prior = await version(pointer.previous);
        if (!prior.index.projects.some(p => p.project_id === id)) throw error;
        const value = await part(prior, 'projects/' + id + '.json');
        if (value.project_id !== id || !Array.isArray(value.sources) || !Array.isArray(value.milestones)) throw error;
        prior.stale = true; good = prior;
        return { state: prior, detail: value };
      }
    }
    return { load, detail };
  }
  const api = { readFilters, buildHash, mw, dateLabel, sourceURL, below, selectProjects, searchProjects, projectCapacity, descriptorOK, relativeOK, verifyBytes, createLoader };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.WindMap = api;
  if (!root.document) return;
  const el = (tag, text, className) => {
    const node = document.createElement(tag);
    if (text !== undefined && text !== null) node.textContent = text;
    if (className) node.className = className;
    return node;
  };
  const link = (text, hash) => {
    const a = el('a', text); a.href = hash;
    if (hash.startsWith('#/wind-map')) a.addEventListener('click', event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      const [path, query = ''] = hash.split('?');
      const params = new URLSearchParams(query), current = new URLSearchParams(location.hash.split('?')[1] || '');
      for (const key of ['lat', 'lng', 'level', 'q', ...MAP_VIEW_KEYS]) {
        if (current.has(key)) params.set(key, current.get(key)); else params.delete(key);
      }
      event.preventDefault(); location.hash = path + '?' + params.toString();
    });
    return a;
  };
  const content = document.getElementById('windMapContent');
  const loader = createLoader();
  let state = null, generation = 0, activeRoute = null, scrollY = 0, sdkPromise = null, lastRouteHash = null, cleanupMap = () => {};
  document.addEventListener('keydown', event => {
    const expanded = content.querySelector('.wm-map-expanded');
    if (!expanded || expanded.inert) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      expanded.querySelector('.wm-expand').click();
    } else if (event.key === 'Tab') {
      const controls = [...expanded.querySelectorAll('a[href], button, select, [tabindex="0"]')]
        .filter(control => !control.disabled && control.getClientRects().length);
      const current = document.activeElement;
      if (controls.length && (!controls.includes(current) || current === (event.shiftKey ? controls[0] : controls.at(-1)))) {
        event.preventDefault();
        (event.shiftKey ? controls.at(-1) : controls[0]).focus();
      }
    }
  });

  function operatorMapLink(label) {
    const anchor = link(label, 'http://127.0.0.1:8974/#map-view');
    anchor.className = 'wm-operator-link';
    anchor.target = '_blank';
    anchor.rel = 'noopener noreferrer';
    return anchor;
  }

  function mapFrame(filters) {
    const frame = el('div', null, 'wm-map');
    const viewport = el('div', null, 'wm-map-viewport');
    viewport.id = 'wm-map-viewport';
    let returnFocus = null;
    const toolbar = el('div', null, 'wm-map-toolbar');
    toolbar.setAttribute('role', 'group');
    toolbar.setAttribute('aria-label', '지도 조작');
    const actions = el('div', null, 'wm-map-actions');
    const operatorLink = operatorMapLink('운영 PC에서 발전소 검색');
    operatorLink.setAttribute('aria-describedby', 'wm-map-status-message');
    const toggle = el('button', '지도 전체 화면', 'wm-expand');
    toggle.type = 'button';
    toggle.setAttribute('aria-controls', viewport.id);
    toggle.setAttribute('aria-pressed', 'false');
    const setExpanded = expanded => {
      frame.classList.toggle('wm-map-expanded', expanded);
      toggle.setAttribute('aria-pressed', String(expanded));
      toggle.textContent = expanded ? '전체 화면 닫기' : '지도 전체 화면';
      if (expanded) {
        toggle.focus({ preventScroll: true });
      } else {
        (returnFocus || toggle).focus({ preventScroll: true });
        returnFocus = null;
      }
    };
    function changeExpanded(expanded) {
      filters.view = expanded ? 'large' : undefined;
      setExpanded(expanded);
      updateMapURL({ view: filters.view });
    }
    function updateMapURL(changes) {
      const [path, query] = location.hash.split('?');
      const params = new URLSearchParams(query);
      for (const [key, value] of Object.entries(changes)) {
        if (value === undefined) params.delete(key);
        else params.set(key, value);
      }
      const suffix = params.toString();
      const hash = path + (suffix ? '?' + suffix : '');
      if (hash !== location.hash) history.replaceState(history.state, '', hash);
      lastRouteHash = location.hash;
      view.boundary.updateProjectLinks();
    }
    toggle.onclick = () => changeExpanded(!frame.classList.contains('wm-map-expanded'));
    frame.addEventListener('keydown', event => {
      if (event.key !== 'Escape' || !frame.classList.contains('wm-map-expanded')) return;
      event.preventDefault();
      changeExpanded(false);
    });
    const mapHelp = el('span', '시·도를 선택하거나 지도 확대·축소 버튼을 사용하세요.', 'wm-map-help');
    mapHelp.id = 'wm-map-help';
    const status = el('div', null, 'wm-map-status');
    const statusMessage = el('p', null, 'wm-map-status-message');
    statusMessage.id = 'wm-map-status-message';
    statusMessage.setAttribute('role', 'status');
    const retry = el('button', '공개 자료 다시 확인'); retry.type = 'button'; retry.hidden = true;
    status.append(statusMessage, retry);
    actions.append(toggle, operatorLink);
    toolbar.append(actions, mapHelp);
    frame.append(toolbar, status, viewport);
    const view = { frame, viewport, toolbar, mapHelp, operatorLink, status, statusMessage, retry, setExpanded, updateMapURL, openFrom(button) {
      if (!frame.classList.contains('wm-map-expanded')) {
        returnFocus = button;
        changeExpanded(true);
      }
      toggle.focus({ preventScroll: true });
    } };
    return view;
  }
  function loadSDK() {
    if (sdkPromise) return sdkPromise;
    sdkPromise = (async () => {
      const response = await fetch('config/wind-map-public.json', { cache: 'no-store' });
      if (!response.ok) throw new Error('지도 연결 준비 중');
      const config = await response.json();
      if (!/^[a-f0-9]{32}$/i.test(config.kakao_javascript_key || '')) throw new Error('지도 연결 준비 중');
      return new Promise((resolve, reject) => {
        const script = document.createElement('script');
        const timer = setTimeout(() => reject(new Error('지도 응답 지연')), 12000);
        script.src = 'https://dapi.kakao.com/v2/maps/sdk.js?autoload=false&libraries=clusterer&appkey=' + encodeURIComponent(config.kakao_javascript_key);
        script.onerror = () => { clearTimeout(timer); reject(new Error('지도 연결 오류')); };
        script.onload = () => {
          if (!root.kakao?.maps?.load) { clearTimeout(timer); reject(new Error('지도 연결 오류')); return; }
          root.kakao.maps.load(() => { clearTimeout(timer); resolve(root.kakao.maps); });
        };
        document.head.append(script);
      });
    })();
    return sdkPromise.catch(error => { sdkPromise = null; throw error; });
  }
  let boundarySource;
  function loadBoundarySource() {
    if (!boundarySource) boundarySource = (async () => {
      const response = await fetch(BOUNDARY_URL, {
        cache: 'no-cache', signal: AbortSignal.timeout?.(10000),
      });
      if (!response.ok) throw new Error('시·도 경계를 불러올 수 없습니다.');
      const document = new DOMParser().parseFromString(await response.text(), 'image/svg+xml');
      const paths = [...document.querySelectorAll('svg > path[data-province][d]')];
      const names = new Set(paths.map(path => path.getAttribute('data-province')));
      if (paths.length !== PROVINCE_EXTENTS.length || !PROVINCE_EXTENTS.every(([name]) => names.has(name))) {
        throw new Error('시·도 경계 목록이 일치하지 않습니다.');
      }
      return { paths, labels: document.querySelectorAll('svg > text') };
    })().catch(() => { boundarySource = null; return null; });
    return boundarySource;
  }
  function provinceMap(projects, filters, map) {
    const ns = 'http://www.w3.org/2000/svg';
    const container = el('div', null, 'wm-province-container');
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('viewBox', '0 0 650 610');
    svg.setAttribute('tabindex', '0');
    svg.setAttribute('aria-describedby', 'wm-map-help');
    svg.classList.add('wm-province-map');
    const boundaries = document.createElementNS(ns, 'g');
    const markers = document.createElementNS(ns, 'g');
    svg.append(boundaries, markers);
    const boundaryNotice = el('div', null, 'wm-boundary-notice');
    const boundaryMessage = el('p', null);
    boundaryMessage.setAttribute('role', 'status');
    const boundaryRetry = el('button', '시·도 경계 다시 불러오기');
    boundaryRetry.type = 'button';
    boundaryNotice.append(boundaryMessage, boundaryRetry);
    const point = ({ longitude, latitude }) => [(longitude - 124.1) * 80 + 5, (38.85 - latitude) * 95 + 12];
    function setProjects(items) {
      markers.replaceChildren();
      for (const p of items) {
        if (!p.coordinate) continue;
        const { longitude, latitude } = p.coordinate;
        if (!Number.isFinite(longitude) || !Number.isFinite(latitude)) continue;
        const marker = document.createElementNS(ns, 'a');
        marker.dataset.projectId = p.project_id;
        marker.setAttribute('href', buildHash(filters, p.project_id));
        marker.setAttribute('aria-label', p.name);
        const [x, y] = point(p.coordinate);
        const dot = document.createElementNS(ns, 'circle');
        dot.setAttribute('cx', x);
        dot.setAttribute('cy', y);
        dot.setAttribute('r', '4.5');
        const title = document.createElementNS(ns, 'title');
        title.textContent = p.name;
        marker.append(title, dot);
        markers.append(marker);
      }
      svg.setAttribute('aria-label', markers.childElementCount
        ? '대한민국 시·도 경계와 발전소 위치' : '대한민국 시·도 경계');
    }
    setProjects(projects);
    let zoom = filters.mapZoom ?? 1, centerX = filters.mapX ?? 325, centerY = filters.mapY ?? 305;
    let interacted = zoom > 1;
    const zoomIn = el('button', '확대 +');
    zoomIn.setAttribute('aria-label', '지도 확대');
    zoomIn.title = '지도 확대';
    const zoomOut = el('button', '축소 −');
    zoomOut.setAttribute('aria-label', '지도 축소');
    zoomOut.title = '지도 축소';
    const reset = el('button', '전국 보기');
    const province = el('select');
    province.setAttribute('aria-label', '시·도로 이동');
    province.append(new Option('시·도로 이동', ''));
    for (const [name, , , , , label] of PROVINCE_EXTENTS) province.append(new Option(label, name));
    province.value = filters.mapProvince ?? '';
    function selectProvince(name) {
      const extent = PROVINCE_EXTENTS.find(([candidate]) => candidate === name);
      if (!extent) return;
      province.value = name;
      const [, left, top, right, bottom] = extent;
      interacted = true;
      zoom = Math.min(8, 650 / (right - left + 52), 610 / (bottom - top + 52));
      centerX = (left + right) / 2;
      centerY = (top + bottom) / 2;
      updateView();
      saveView();
    }
    province.onchange = () => province.value ? selectProvince(province.value) : map.resetView();
    function updateView() {
      const width = 650 / zoom, height = 610 / zoom;
      centerX = Math.max(width / 2, Math.min(650 - width / 2, centerX));
      centerY = Math.max(height / 2, Math.min(610 - height / 2, centerY));
      svg.setAttribute('viewBox', `${centerX - width / 2} ${centerY - height / 2} ${width} ${height}`);
      svg.classList.toggle('wm-pannable', zoom > 1);
      map.updateZoomButtons({ atMinimum: zoom === 1, atMaximum: zoom === 8, isDefault: zoom === 1 });
      highlightProvince();
    }
    function highlightProvince() {
      for (const boundary of boundaries.querySelectorAll('[data-province]')) {
        boundary.classList.toggle('wm-province-selected', boundary.dataset.province === province.value);
      }
    }
    function saveView() {
      const parameters = {
        mapZoom: zoom === 1 ? undefined : Number(zoom.toFixed(8)),
        mapX: zoom === 1 ? undefined : Number(centerX.toFixed(6)),
        mapY: zoom === 1 ? undefined : Number(centerY.toFixed(6)),
        mapProvince: zoom === 1 ? undefined : province.value || undefined
      };
      Object.assign(filters, parameters);
      if (map.frame.isConnected && lastRouteHash === location.hash) map.updateMapURL(parameters);
    }
    function changeZoom(factor, anchorX = centerX, anchorY = centerY) {
      interacted = true;
      const next = Math.max(1, Math.min(8, zoom * factor));
      centerX = anchorX + (centerX - anchorX) * zoom / next;
      centerY = anchorY + (centerY - anchorY) * zoom / next;
      zoom = next;
      updateView();
    }
    const controls = el('div', null, 'wm-zoom-controls');
    for (const button of [zoomIn, zoomOut, reset]) button.type = 'button';
    zoomIn.onclick = () => map.changeLevel(1);
    zoomOut.onclick = () => map.changeLevel(-1);
    reset.onclick = () => map.resetView();
    map.changeLevel = step => { changeZoom(1.5 ** step); saveView(); };
    map.resetView = () => { province.value = ''; changeZoom(1 / zoom); saveView(); };
    map.updateZoomButtons = ({ atMinimum, atMaximum, isDefault }) => {
      zoomIn.disabled = atMaximum;
      zoomOut.disabled = atMinimum;
      reset.disabled = isDefault;
      if (isDefault) province.value = '';
    };
    controls.append(zoomIn, zoomOut, reset, province);
    map.toolbar.insertBefore(controls, map.mapHelp);
    updateView();
    function zoomAt(factor, clientX, clientY) {
      const transform = svg.getScreenCTM();
      if (!transform) return;
      const anchor = new DOMPoint(clientX, clientY).matrixTransform(transform.inverse());
      changeZoom(factor, anchor.x, anchor.y);
    }
    let wheelTimer;
    svg.addEventListener('wheel', event => {
      if (!event.deltaY) return;
      const zoomingIn = event.deltaY < 0;
      if (!map.frame.classList.contains('wm-map-expanded') && (zoomingIn ? zoom === 8 : zoom === 1)) return;
      event.preventDefault();
      zoomAt(zoomingIn ? 1.2 : 1 / 1.2, event.clientX, event.clientY);
      clearTimeout(wheelTimer);
      wheelTimer = setTimeout(saveView, 160);
    }, { passive: false });
    svg.addEventListener('dblclick', event => {
      if (event.target.closest('a')) return;
      zoomAt(1.5, event.clientX, event.clientY);
      saveView();
    });
    svg.addEventListener('keydown', event => {
      if (event.target !== svg || event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key === '+' || event.key === '=') changeZoom(1.5);
      else if (event.key === '-') changeZoom(1 / 1.5);
      else if (event.key === '0') changeZoom(1 / zoom);
      else {
        const direction = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[event.key];
        if (zoom === 1 || !Array.isArray(direction)) return;
        centerX += direction[0] * 65 / zoom;
        centerY += direction[1] * 61 / zoom;
        updateView();
      }
      event.preventDefault();
      saveView();
    });
    let drag = null;
    let pinchDistance = 0;
    let suppressProvinceClick = false;
    function pinch(event) {
      if (event.touches.length !== 2) {
        if (pinchDistance) saveView();
        pinchDistance = 0;
        return;
      }
      event.preventDefault();
      drag = null;
      suppressProvinceClick = true;
      const first = event.touches[0], second = event.touches[1];
      const distance = Math.hypot(first.clientX - second.clientX, first.clientY - second.clientY);
      if (distance && pinchDistance) {
        zoomAt(distance / pinchDistance, (first.clientX + second.clientX) / 2, (first.clientY + second.clientY) / 2);
      }
      pinchDistance = distance;
    }
    for (const type of ['touchstart', 'touchmove', 'touchend', 'touchcancel']) {
      svg.addEventListener(type, pinch, { passive: false });
    }
    svg.addEventListener('pointerdown', event => {
      if (!event.isPrimary || event.button !== 0) return;
      suppressProvinceClick = false;
      if (zoom === 1 || event.target.closest('a')) return;
      drag = { id: event.pointerId, x: event.clientX, y: event.clientY, centerX, centerY, scale: svg.getScreenCTM()?.a };
    });
    svg.addEventListener('pointermove', event => {
      if (drag?.id !== event.pointerId || !drag.scale) return;
      if (!suppressProvinceClick) {
        if (Math.hypot(event.clientX - drag.x, event.clientY - drag.y) < 6) return;
        suppressProvinceClick = true;
        svg.setPointerCapture(event.pointerId);
      }
      centerX = drag.centerX - (event.clientX - drag.x) / drag.scale;
      centerY = drag.centerY - (event.clientY - drag.y) / drag.scale;
      updateView();
    });
    function endDrag() {
      if (drag && suppressProvinceClick) saveView();
      drag = null;
    }
    for (const type of ['pointerup', 'pointercancel', 'lostpointercapture', 'pointerleave']) svg.addEventListener(type, endDrag);
    boundaries.addEventListener('click', event => {
      const name = event.target.dataset.province;
      if (name && !suppressProvinceClick) selectProvince(name);
    });
    async function renderBoundaries() {
      boundaryNotice.hidden = false;
      boundaryMessage.textContent = '시·도 경계를 불러오고 있습니다…';
      boundaryRetry.hidden = true;
      const source = await loadBoundarySource();
      if (!source) {
        boundaryMessage.textContent = '시·도 경계를 불러오지 못했습니다.';
        boundaryRetry.hidden = false;
        return;
      }
      for (const original of source.paths) {
        const path = document.createElementNS(ns, 'path');
        path.dataset.province = original.getAttribute('data-province');
        path.setAttribute('d', original.getAttribute('d'));
        const title = document.createElementNS(ns, 'title');
        title.textContent = path.dataset.province;
        path.append(title);
        boundaries.append(path);
      }
      for (const original of source.labels) {
        const label = document.createElementNS(ns, 'text');
        label.classList.add('wm-province-label');
        for (const key of ['x', 'y']) label.setAttribute(key, original.getAttribute(key));
        label.textContent = original.textContent;
        boundaries.append(label);
      }
      boundaryNotice.hidden = true;
      highlightProvince();
    }
    boundaryRetry.onclick = renderBoundaries;
    container.append(svg, boundaryNotice);
    void renderBoundaries();
    map.centerOn = coordinate => {
      interacted = true;
      [centerX, centerY] = point(coordinate);
      zoom = Math.max(zoom, 4);
      updateView();
      saveView();
    };
    return { container, setProjects, updateProjectLinks() {
      for (const marker of markers.children) marker.setAttribute('href', buildHash(filters, marker.dataset.projectId));
    }, wasUsed: () => interacted || container.contains(document.activeElement) || controls.contains(document.activeElement) };
  }
  async function renderMap(view, projects, filters, ticket) {
    const { viewport: host, boundary } = view;
    boundary.setProjects(projects);
    try {
      const maps = await loadSDK();
      if (ticket !== generation || !host.isConnected) return;
      if (boundary.wasUsed() || host.parentElement.classList.contains('wm-map-expanded')) return;
      const canvas = el('div', null, 'wm-map-canvas');
      canvas.setAttribute('aria-label', '육상풍력 사업 위치 지도'); host.append(canvas);
      const map = new maps.Map(canvas, { center: new maps.LatLng(filters.lat, filters.lng), level: filters.level });
      const defaultCenter = new maps.LatLng(36.1, 127.8);
      const updateZoomButtons = () => {
        const level = map.getLevel(), center = map.getCenter();
        view.updateZoomButtons({ atMinimum: level >= 14, atMaximum: level <= 1,
          isDefault: level === 12 && Math.abs(center.getLat() - 36.1) < .000001 && Math.abs(center.getLng() - 127.8) < .000001 });
      };
      const province = view.toolbar.querySelector('select');
      const chooser = el('div', null, 'wm-marker-chooser'); chooser.hidden = true; host.append(chooser);
      const markerProjects = new Map();
      const markers = projects.filter(p => p.coordinate).map(p => {
        const marker = new maps.Marker({ position: new maps.LatLng(p.coordinate.latitude, p.coordinate.longitude), title: p.name });
        markerProjects.set(marker, p);
        maps.event.addListener(marker, 'click', () => {
          const same = projects.filter(q => q.coordinate && q.coordinate.latitude === p.coordinate.latitude && q.coordinate.longitude === p.coordinate.longitude);
          if (same.length === 1) location.hash = buildHash(filters, p.project_id);
          else choose(same);
        });
        return marker;
      });
      function choose(items) {
        chooser.replaceChildren(el('strong', '같은 위치의 사업 선택'));
        const close = el('button', '닫기'); close.type = 'button'; close.onclick = () => { chooser.hidden = true; };
        chooser.append(close);
        items.forEach(p => chooser.append(link(p.name, buildHash(filters, p.project_id))));
        chooser.hidden = false;
      }
      const clusterer = new maps.MarkerClusterer({ map, averageCenter: true, minLevel: 6, disableClickZoom: true, markers });
      const clusterClick = cluster => {
        const members = cluster.getMarkers().map(m => markerProjects.get(m)).filter(Boolean);
        if (map.getLevel() <= 6 || new Set(members.map(p => p.coordinate.longitude + ',' + p.coordinate.latitude)).size === 1) choose(members);
        else map.setLevel(Math.max(1, map.getLevel() - 2), { anchor: cluster.getCenter() });
      };
      maps.event.addListener(clusterer, 'clusterclick', clusterClick);
      const idle = () => {
        if (ticket !== generation) return;
        updateZoomButtons();
        const center = map.getCenter();
        filters.lat = Number(center.getLat().toFixed(6)); filters.lng = Number(center.getLng().toFixed(6)); filters.level = map.getLevel();
        history.replaceState(history.state, '', buildHash(filters, activeRoute?.projectId));
        lastRouteHash = location.hash;
      };
      maps.event.addListener(map, 'idle', idle);
      const resize = new ResizeObserver(() => map.relayout());
      resize.observe(canvas);
      cleanupMap = () => {
        resize.disconnect();
        maps.event.removeListener(map, 'idle', idle);
        maps.event.removeListener(clusterer, 'clusterclick', clusterClick);
        clusterer.clear(); markers.forEach(m => m.setMap(null));
      };
      view.centerOn = ({ latitude, longitude }) => {
        map.setLevel(Math.min(map.getLevel(), 6));
        map.setCenter(new maps.LatLng(latitude, longitude));
      };
      view.changeLevel = step => map.setLevel(Math.max(1, Math.min(14, map.getLevel() - step)));
      view.resetView = () => { province.value = ''; map.setLevel(12); map.setCenter(defaultCenter); };
      province.onchange = () => {
        const extent = PROVINCE_EXTENTS.find(([name]) => name === province.value);
        if (!extent) { view.resetView(); return; }
        const [, left, top, right, bottom] = extent;
        const first = new maps.LatLng(38.85 - (bottom - 12) / 95, 124.1 + (left - 5) / 80);
        const second = new maps.LatLng(38.85 - (top - 12) / 95, 124.1 + (right - 5) / 80);
        const bounds = new maps.LatLngBounds(first, second);
        map.setBounds(bounds, 28, 28, 28, 28);
      };
      updateZoomButtons();
      boundary.container.remove();
    } catch (_) {
      if (ticket !== generation) return;
      if (host.childElementCount > 1) host.replaceChildren(boundary.container);
    }
  }
  function stat(title, value, note) {
    const card = el('div', null, 'wm-stat');
    card.append(el('span', title), el('strong', value), el('small', note)); return card;
  }
  function renderOverview(data, filters, ticket, map) {
    const regions = data.regions.regions;
    if (!regions.some(r => r.id === filters.region)) filters.region = 'KR';
    const selected = regions.find(r => r.id === filters.region);
    const rowFor = scope => data.regions.totals[scope].find(r => r.region_id === filters.region);
    const row = rowFor(filters.scope);
    const intro = el('div', null, 'wm-intro');
    intro.append(el('p', 'ONSHORE WIND · PERMIT ATLAS', 'wm-eyebrow'), el('h1', '풍력대동여지도'),
      el('p', '전국 육상풍력의 허가 현황과 사업별 진행 근거를 살펴봅니다.', 'wm-muted'));
    const badges = el('div', null, 'wm-badges');
    badges.append(el('span', '기준일 ' + data.regions.as_of), el('span', '반영 분기 ' + (data.regions.quarters.join(' · ') || '미확인')));
    intro.append(badges); content.append(intro);
    if (data.manifest.preview) content.append(el('p', '검증용 예시 · 운영 통계가 아닙니다.', 'wm-warning'));
    if (data.stale) content.append(el('p', '최신 자료를 확인하지 못해 직전 정상본을 표시합니다. 기준일 ' + data.regions.as_of, 'wm-warning'));
    const filtersBar = el('div', null, 'wm-filters');
    const regionSelect = el('select'); regionSelect.setAttribute('aria-label', '조회 지역');
    regions.forEach(r => { const o = el('option', (r.parent_id && r.parent_id !== 'KR' ? '　' : '') + r.name); o.value = r.id; regionSelect.append(o); });
    regionSelect.value = filters.region;
    regionSelect.onchange = () => { filters.region = regionSelect.value; location.hash = buildHash(filters); };
    const scopeSelect = el('select'); scopeSelect.setAttribute('aria-label', '허가 상태');
    Object.entries(SCOPES).forEach(([value, name]) => { const o = el('option', name); o.value = value; scopeSelect.append(o); });
    scopeSelect.value = filters.scope; scopeSelect.onchange = () => { filters.scope = scopeSelect.value; location.hash = buildHash(filters); };
    const refresh = el('button', '자료 새로고침'); refresh.type = 'button'; refresh.onclick = () => api.activate({ ...activeRoute, params: new URLSearchParams(location.hash.split('?')[1] || '') }, true);
    filtersBar.append(regionSelect, scopeSelect, refresh); content.append(filtersBar);
    const stats = el('div', null, 'wm-stats');
    stats.append(stat(selected.name + ' · 유효 EBL', mw(rowFor('valid')?.display_capacity_w), (rowFor('valid')?.permit_count || 0) + '개 허가'),
      stat('유효성 확인 중', mw(rowFor('review')?.display_capacity_w), '만료·충돌·효력일 후속 확인'),
      stat('가결 · 허가일 미확인', mw(rowFor('approved_pending')?.display_capacity_w), '유효 EBL에 포함하지 않음'),
      stat('검사 확인 설비', mw(data.regions.inspection_totals?.find(r => r.region_id === filters.region)?.display_capacity_w), '설비별 합격 근거로 별도 집계'));
    content.append(stats);
    content.append(el('p', (COVERAGE[row?.coverage] || '자료 미확보') + ' · 선택 상태의 하위 지역 미배분 ' + mw(row?.unallocated_w) +
      ' · 검토 대기 ' + data.regions.pending_count + '건', 'wm-coverage'));
    const projects = selectProjects(data.index.projects, filters, regions);
    content.append(map.frame);
    content.append(el('p', '지도 숫자는 묶인 사업 마커 수입니다. 행정구역 합계는 지도 이동·확대와 관계없이 유지됩니다. 좌표 미확인 사업은 목록에 포함됩니다.', 'wm-muted'));
    renderMap(map, projects, filters, ticket);
    const grid = el('div', null, 'wm-grid');
    const regionSection = el('section', null, 'wm-panel'); regionSection.append(el('h2', selected.name + ' 지역별 현황'));
    if (selected.parent_id) regionSection.append(link('← 상위 지역', buildHash({ ...filters, region: selected.parent_id })));
    const table = el('table', null, 'wm-table'); const head = el('thead'), hrow = el('tr');
    ['지역', SCOPES[filters.scope], '허가', '수집 범위'].forEach(t => hrow.append(el('th', t))); head.append(hrow); table.append(head);
    const body = el('tbody');
    const rows = data.regions.totals[filters.scope].filter(r => r.parent_id === filters.region);
    for (const r of rows.length ? rows : [row]) {
      if (!r) continue;
      const tr = el('tr'), td = el('td'); td.append(link(r.name, buildHash({ ...filters, region: r.region_id })));
      tr.append(td, el('td', mw(r.display_capacity_w)), el('td', r.has_observations ? String(r.permit_count) : '—'), el('td', COVERAGE[r.coverage])); body.append(tr);
    }
    table.append(body); regionSection.append(table);
    const projectSection = el('section', null, 'wm-panel');
    projectSection.append(el('h2', '선택 지역의 사업 ' + projects.length));
    const list = el('ul', null, 'wm-project-list');
    projects.forEach(p => {
      const item = el('li'), a = link(p.name, buildHash(filters, p.project_id));
      a.addEventListener('click', () => { scrollY = root.scrollY; });
      item.append(a, el('strong', mw(projectCapacity(p, filters, regions))), el('small', p.coordinate ? p.coordinate.approximate ? '필지 대표점 · 근사' : '근거 확인 위치' : '좌표 미확인'));
      if (p.coordinate) {
        const locate = el('button', '지도에서 보기', 'wm-locate');
        locate.type = 'button';
        locate.setAttribute('aria-label', p.name + ' 지도에서 보기');
        locate.onclick = () => {
          scrollY = root.scrollY;
          map.openFrom(locate);
          map.centerOn(p.coordinate);
        };
        item.append(locate);
      }
      list.append(item);
    });
    if (!projects.length) projectSection.append(el('p', '선택한 범위에서 확인된 사업이 없습니다. 자료 미확보 지역은 0 MW로 해석하지 않습니다.', 'wm-muted'));
    projectSection.append(list); grid.append(regionSection, projectSection); content.append(grid);
    const search = el('section', null, 'wm-panel wm-search'); search.append(el('h2', '전국 사업명·과거명 검색'));
    const input = el('input'); input.type = 'search'; input.placeholder = '사업명을 입력하세요'; input.setAttribute('aria-label', '전국 사업 검색'); input.value = filters.q;
    const results = el('ul', null, 'wm-project-list');
    function updateSearch() {
      filters.q = input.value.slice(0, 120);
      history.replaceState(history.state, '', buildHash(filters, activeRoute?.projectId));
      lastRouteHash = location.hash;
      results.replaceChildren();
      searchProjects(data.index.projects, filters.q).forEach(p => { const li = el('li'); li.append(link(p.name, buildHash(filters, p.project_id))); results.append(li); });
      if (filters.q && !results.children.length) results.append(el('li', '일치하는 공개 사업이 없습니다.'));
    }
    input.addEventListener('input', updateSearch); search.append(input, results); content.append(search);
    if (filters.q) updateSearch();
    content.append(el('p', '자료 확인 범위: ' + data.regions.known_at + ' · 버전 ' + data.descriptor.snapshot_id, 'wm-footnote'));
  }
  function renderDetail(detail, filters) {
    const panel = el('section', null, 'wm-detail'); panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-modal', 'true'); panel.setAttribute('aria-labelledby', 'wmDetailTitle');
    const close = link('상세 닫기 ×', buildHash(filters)); close.className = 'wm-close';
    const title = el('h2', detail.name); title.id = 'wmDetailTitle'; title.tabIndex = -1;
    panel.append(close, el('p', detail.name_kind === 'register_name' ? '대장 표기' : '허가 사업명', 'wm-eyebrow'), title);
    if (detail.aliases?.length) panel.append(el('p', '과거명: ' + detail.aliases.map(a => a.name + (a.until ? ' (~' + a.until + ')' : '')).join(', ')));
    if (detail.site_location) {
      const locationSource = { environmental_assessment: '환경영향평가', electricity_business_permit: '발전사업허가', development_permit: '개발행위허가', construction_plan_approval: '공사계획인가' };
      panel.append(el('p', '사업지: ' + detail.site_location.addresses.join(', ')),
        el('p', (locationSource[detail.site_location.source_type] || '인허가 문서') + ' · ' + dateLabel(detail.site_location.date), 'wm-muted'));
    }
    if (detail.location_warning) panel.append(el('p', detail.location_warning, 'wm-muted'));
    if (!detail.coordinate) panel.append(el('p', '확인된 좌표가 없어 지도 핀을 표시하지 않습니다.', 'wm-muted'));
    if (detail.coordinate?.approximate) panel.append(el('p', '필지 대표점 · 근사 위치', 'wm-muted'));
    const sourceMap = new Map(detail.sources.map(s => [s.id, s]));
    function evidence(ids) {
      const box = el('details', null, 'wm-evidence'); box.append(el('summary', '근거 ' + ids.length + '건'));
      ids.forEach(id => {
        const s = sourceMap.get(id); if (!s) return;
        const article = el('article');
        article.append(el('strong', s.agency + ' · ' + s.title), el('p', [s.document_number, s.page ? s.page + '쪽' : '', s.section].filter(Boolean).join(' · ')),
          el('blockquote', s.quote), el('small', '확인일 ' + s.checked_at));
        const url = sourceURL(s.url);
        if (url) { const a = link('공개 원문 열기 ↗', url); a.target = '_blank'; a.rel = 'noopener noreferrer'; article.append(a); }
        box.append(article);
      });
      return box;
    }
    if (detail.site_location) panel.append(evidence([detail.site_location.evidence_id]));
    detail.permits.forEach(p => {
      const section = el('section', null, 'wm-permit');
      section.append(el('h3', p.authority + ' · ' + p.number), el('strong', mw(p.capacity_w) + ' · ' + SCOPES[p.status]));
      const dl = el('dl');
      [['최초 EBL', p.first_ebl_date ? dateLabel(p.first_ebl_date) : '최초 허가일 미확인'],
        ['현 용량 EBL', dateLabel(p.capacity_ebl_date)], ['사업준비기한', dateLabel(p.preparation_deadline)],
        ['공사계획 인가기간 종료', dateLabel(p.construction_plan_deadline)], ['현 사업자', p.operator || '공개자료 미확인']].forEach(([k, v]) => { dl.append(el('dt', k), el('dd', v)); });
      section.append(dl);
      if (p.conflicts.length) section.append(el('p', '자료 확인 중 · 효력일 또는 유효성에 후속 확인이 필요합니다.', 'wm-warning'));
      section.append(evidence(p.evidence_ids));
      const history = el('details'); history.append(el('summary', '허가 변경 이력'));
      p.history.forEach(event => {
        const item = el('div', null, 'wm-history');
        item.append(el('p', dateLabel(event.date) + ' · ' + (EVENT_NAMES[event.type] || event.type) + (event.capacity_w !== undefined ? ' · ' + mw(event.capacity_w) : '')));
        if (event.previous_capacity_w !== undefined && event.capacity_w !== undefined) item.append(el('small', '변경량 ' + ((event.capacity_w - event.previous_capacity_w) >= 0 ? '+' : '') + mw(event.capacity_w - event.previous_capacity_w)));
        item.append(evidence([event.evidence_id])); history.append(item);
      });
      section.append(history); panel.append(section);
    });
    const milestones = el('section'); milestones.append(el('h3', '인허가·공사 진행'));
    Object.entries(TYPES).forEach(([type, name]) => {
      const group = el('div', null, 'wm-milestone'); group.append(el('h4', name));
      const rows = detail.milestones.filter(m => m.type === type);
      if (!rows.length) group.append(el('p', '공개자료 미확인', 'wm-muted'));
      rows.forEach(m => {
        const assessment = { main: '환경영향평가', small: '소규모 평가', strategic: '전략 평가' };
        const stage = { draft: '초안', main: '본안', reconsultation: '재협의', change: '변경협의' };
        const context = [m.disposition_kind === 'initial' ? '최초' : m.disposition_kind === 'amendment' ? '변경' : '', m.assessment_type ? assessment[m.assessment_type] : '', m.stage ? stage[m.stage] : '',
          m.round ? m.round + '차' : '', m.equipment?.join(' · ')].filter(Boolean).join(' / ');
        group.append(el('p', (m.conflict ? '자료 상충 · ' : '') + context + (context ? ' · ' : '') + (m.type === 'environment' && m.status === 'applied' ? '신청 후 협의 중' : STATES[m.status]) + ' · ' + dateLabel(m.date)),
          el('small', '적용 허가: ' + m.permit_ids.map(id => detail.permits.find(p => p.permit_id === id)?.number || id).join(', ')), evidence([m.evidence_id]));
      });
      milestones.append(group);
    });
    if (detail.construction_start_window) {
      const w = detail.construction_start_window;
      milestones.append(el('p', w.inferred_month ? w.inferred_month + ' 착공 추정' : dateLabel(w.date) + ' 사이 착공'), evidence(w.evidence_ids));
    }
    if (detail.inspection) milestones.append(el('p', (detail.inspection.all_passed ? '전 설비 검사 완료 · ' : '확인된 검사 설비 · ') + mw(detail.inspection.capacity_w)), evidence(detail.inspection.evidence_ids));
    panel.append(milestones);
    document.body.classList.add('wm-dialog-open');
    const sidebar = document.querySelector('.site-sidebar'); if (sidebar) sidebar.inert = true;
    [...content.children].forEach(child => { child.inert = true; });
    const backdrop = el('div', null, 'wm-backdrop'); backdrop.append(panel); content.append(backdrop);
    title.focus();
    panel.addEventListener('keydown', event => {
      if (event.key === 'Escape') { event.preventDefault(); location.hash = buildHash(filters); }
      if (event.key === 'Tab') {
        const focusable = [...panel.querySelectorAll('a,button,input,select,summary,[tabindex="0"]')];
        if (!focusable.length) return;
        const first = focusable[0], last = focusable.at(-1);
        if (event.shiftKey && (document.activeElement === first || document.activeElement === title)) { event.preventDefault(); last.focus(); }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
      }
    });
  }
  api.activate = async function (route, force) {
    if (route.page !== 'wind-map') {
      ++generation; cleanupMap(); cleanupMap = () => {}; lastRouteHash = null;
      content.querySelector('.wm-map-expanded')?.classList.remove('wm-map-expanded');
      document.body.classList.remove('wm-dialog-open');
      const sidebar = document.querySelector('.site-sidebar'); if (sidebar) sidebar.inert = false;
      return;
    }
    if (!force && lastRouteHash === location.hash && activeRoute?.page === 'wind-map') return;
    lastRouteHash = location.hash;
    document.body.classList.remove('wm-dialog-open');
    const sidebar = document.querySelector('.site-sidebar'); if (sidebar) sidebar.inert = false;
    const ticket = ++generation; cleanupMap(); cleanupMap = () => {};
    const returning = !!activeRoute?.projectId && !route.projectId;
    if (!activeRoute?.projectId && route.projectId) scrollY = root.scrollY;
    activeRoute = route;
    const filters = readFilters(route.params);
    const map = mapFrame(filters);
    map.boundary = provinceMap([], filters, map);
    map.viewport.append(map.boundary.container);
    const { status, statusMessage, retry } = map;
    content.replaceChildren(el('h1', '풍력대동여지도'), map.frame);
    if (filters.view === 'large') map.setExpanded(true);
    async function loadOverview(reload) {
      statusMessage.textContent = '공개 발전소 자료를 확인하고 있습니다…';
      retry.disabled = true;
      try {
        if (!state || reload) state = await loader.load();
        if (ticket !== generation) return;
        let detail = null, detailError = null;
        if (route.projectId) {
          try { const loaded = await loader.detail(state, route.projectId); state = loaded.state; detail = loaded.detail; }
          catch (error) { detailError = error.message; }
        }
        if (ticket !== generation) return;
        const focused = map.frame.contains(document.activeElement) ? document.activeElement : null;
        content.replaceChildren();
        map.frame.classList.add('wm-map-ready');
        status.hidden = true;
        renderOverview(state, filters, ticket, map);
        map.operatorLink.hidden = state.index.projects.length > 0;
        focused?.focus({ preventScroll: true });
        if (detail) renderDetail(detail, filters);
        else if (detailError) {
          const box = el('div', null, 'wm-warning'); box.append(el('p', detailError), link('사업 목록으로 돌아가기', buildHash(filters))); content.prepend(box);
        }
        if (returning) requestAnimationFrame(() => root.scrollTo(0, scrollY));
      } catch (error) {
        if (ticket !== generation) return;
        const unpublished = error instanceof UnpublishedSnapshot;
        statusMessage.textContent = unpublished
          ? '공개 발전소 자료 발행 전입니다. 지도 서버가 실행 중인 PC에서는 발전소 검색을 새 탭에서 열 수 있습니다.'
          : '공개 발전소 자료를 불러오지 못했습니다. 시·도 지도는 계속 사용할 수 있습니다.';
        map.frame.classList.toggle('wm-no-public-data', unpublished);
        retry.disabled = false;
        retry.hidden = unpublished;
      }
    }
    retry.onclick = () => loadOverview(true);
    await loadOverview(force);
  };
})(typeof globalThis !== 'undefined' ? globalThis : this);
