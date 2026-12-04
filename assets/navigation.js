(function (root) {
  'use strict';
  function validDate(value) {
    return /^\d{4}-\d{2}-\d{2}$/.test(value || '') &&
      Number.isFinite(Date.parse(value + 'T00:00:00Z')) &&
      new Date(value + 'T00:00:00Z').toISOString().slice(0, 10) === value;
  }
  function parseRoute(hash) {
    const [path, query = ''] = (hash || '#/notices').replace(/^#/, '').split('?');
    if (path === '/wind-map') return { page: 'wind-map', params: new URLSearchParams(query) };
    const windProject = /^\/wind-map\/project\/([A-Za-z0-9_-]{1,100})$/.exec(path);
    if (windProject) return { page: 'wind-map', projectId: windProject[1], params: new URLSearchParams(query) };
    if (path.startsWith('/wind-map/')) return { page: 'wind-map', projectId: 'invalid', params: new URLSearchParams(query) };
    for (const page of ['daily', 'solar']) {
      if (path === '/' + page + '/archive') return { page, tab: 'archive', params: new URLSearchParams(query) };
      if (path === '/' + page + '/dates') return { page, tab: 'dates' };
      if (path === '/' + page) return { page, tab: 'today' };
      const match = new RegExp('^/' + page + '/(\\d{4}-\\d{2}-\\d{2})$').exec(path);
      if (match && validDate(match[1])) return { page, tab: 'dates', date: match[1], params: new URLSearchParams(query) };
    }
    return { page: 'notices' };
  }
  const api = { parseRoute, validDate };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.WindNavigation = api;
  if (!root.document) return;
  const toggle = document.getElementById('menuToggle');
  toggle.addEventListener('click', () => {
    const open = toggle.getAttribute('aria-expanded') !== 'true';
    toggle.setAttribute('aria-expanded', String(open));
    document.getElementById('siteMenu').classList.toggle('is-open', open);
  });
  document.querySelectorAll('#siteMenu a').forEach(link => link.addEventListener('click', () => {
    toggle.setAttribute('aria-expanded', 'false');
    document.getElementById('siteMenu').classList.remove('is-open');
  }));
  let newsReady = false;
  function activateNews(route, force) {
    root.WindNews?.activate(route, force);
    root.SolarNews?.activate(route, force);
  }
  // The atlas and site navigation can start while the deferred news scripts are loading.
  document.addEventListener('DOMContentLoaded', () => {
    newsReady = true;
    activateNews(parseRoute(location.hash), false);
  }, { once: true });

  function activate(force) {
    const route = parseRoute(location.hash);
    document.body.dataset.route = route.page;
    document.getElementById('noticesPage').hidden = route.page !== 'notices';
    document.getElementById('dailyPage').hidden = route.page !== 'daily';
    document.getElementById('solarPage').hidden = route.page !== 'solar';
    document.getElementById('windMapPage').hidden = route.page !== 'wind-map';
    document.querySelectorAll('[data-page]').forEach(link => {
      if (link.dataset.page === route.page) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    });
    document.querySelectorAll('[data-daily-tab], [data-solar-tab]').forEach(link => {
      const selected = route.page === 'solar' ? link.dataset.solarTab : route.page === 'daily' ? link.dataset.dailyTab : null;
      if (selected && selected === route.tab) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    });
    toggle.setAttribute('aria-expanded', 'false');
    document.getElementById('siteMenu').classList.remove('is-open');
    document.title = route.page === 'wind-map' ? '풍력대동여지도 | BRE Workflow' : route.page === 'solar' ? '태양광 일간 시황 | BRE Workflow' : route.page === 'daily' ? '풍력 일간 시황 | BRE Workflow' : '공지 모니터링 | BRE Workflow';
    root.WindMap?.activate(route, !!force);
    if (newsReady) activateNews(route, !!force);
  }
  root.addEventListener('hashchange', () => activate(false));
  document.getElementById('dailyRefresh').addEventListener('click', () => activate(true));
  document.getElementById('solarRefresh').addEventListener('click', () => activate(true));
  document.addEventListener('visibilitychange', () => { if (!document.hidden) activate(false); });
  root.addEventListener('focus', () => activate(false));
  activate(false);
})(typeof globalThis !== 'undefined' ? globalThis : this);
