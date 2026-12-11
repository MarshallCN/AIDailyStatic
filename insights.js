(function () {
  const CATEGORY_COLORS = {
    '应用/产业': '#2563eb',
    '基础设施': '#0891b2',
    '安全': '#dc2626',
    '论文': '#7c3aed',
    '生态': '#16a34a',
    '开源': '#ea580c',
    '观察': '#64748b'
  };
  const ENTITY_COLORS = {
    company: '#2563eb', organization: '#0ea5e9', person: '#f59e0b', model: '#7c3aed', product: '#10b981',
    tool: '#14b8a6', hardware: '#64748b', benchmark: '#ef4444', paper: '#a855f7', policy: '#b45309',
    topic: '#94a3b8', dataset: '#0d9488', facility: '#475569'
  };
  const KIND_LABEL = { news: '新闻', paper: '论文' };

  const state = {
    manifest: window.INSIGHT_MANIFEST || { weeks: [], map: {} },
    map: null,
    report: null,
    week: '',
    clusterId: '',
    resizeTimer: 0,
    graphSimulation: null,
    mapSimulation: null,
    view: {
      map: { mode: '2d', nodeLabels: true, edgeLabels: true },
      graph: { mode: '2d', nodeLabels: true, edgeLabels: true }
    },
    renderers3d: { map: null, graph: null },
    viewSeq: { map: 0, graph: 0 },
    no3d: false
  };

  const $map = document.getElementById('km-map');
  const $chips = document.getElementById('km-chips');
  const $detail = document.getElementById('km-detail');
  const $meta = document.getElementById('km-meta');
  const $graph = document.getElementById('km-graph');
  const $graphTitle = document.getElementById('km-graph-title');
  const $graphMeta = document.getElementById('km-graph-meta');
  const $unassigned = document.getElementById('km-unassigned');
  const $mapPanel = document.getElementById('km-panel');
  const $weekSelect = document.getElementById('week-select');
  const $weekSummary = document.getElementById('week-summary');
  const $weekMeta = document.getElementById('week-meta');
  const $overview = document.getElementById('week-overview');
  const $themes = document.getElementById('week-themes');
  const $empty = document.getElementById('insight-empty');
  const VIEW_HOSTS = { map: $map, graph: $graph };

  function escapeHtml(value) {
    return AnalysisUtils.escapeHtml(value);
  }

  function currentPage() {
    const params = new URLSearchParams();
    if (state.week) params.set('week', state.week);
    if (state.clusterId) params.set('cluster', state.clusterId);
    return 'insights.html' + (params.toString() ? '?' + params.toString() : '');
  }

  function detailLink(articleId) {
    return AnalysisUtils.buildDetailLink({ id: articleId }, currentPage());
  }

  function syncUrl() {
    window.history.replaceState(null, '', currentPage() + window.location.hash);
  }

  function fetchJson(path) {
    const version = encodeURIComponent(state.manifest.version || String(Date.now()));
    return fetch(path + '?v=' + version, { cache: 'no-store' }).then(function (response) {
      if (!response.ok) throw new Error('HTTP ' + response.status);
      return response.json();
    });
  }

  function clusterById(clusterId) {
    return ((state.map && state.map.clusters) || []).find(function (cluster) { return cluster.cluster_id === clusterId; }) || null;
  }

  function evidenceItem(entry) {
    return [
      '<li class="km-evidence-item">',
      '<a href="', detailLink(entry.article_id), '">', escapeHtml(entry.title || entry.label || entry.article_id), '</a>',
      '<span class="km-evidence-meta">', escapeHtml(entry.date || ''), entry.source ? ' · ' + escapeHtml(entry.source) : '',
      entry.kind ? ' · ' + escapeHtml(KIND_LABEL[entry.kind] || entry.kind) : '', '</span>',
      '</li>'
    ].join('');
  }

  function wrapLabel(text, maxChars, maxLines) {
    const chars = Array.from(String(text || ''));
    const lines = [];
    for (let index = 0; index < chars.length && lines.length < maxLines; index += maxChars) {
      lines.push(chars.slice(index, index + maxChars).join(''));
    }
    if (chars.length > maxChars * maxLines && lines.length) {
      lines[lines.length - 1] = lines[lines.length - 1].slice(0, maxChars - 1) + '…';
    }
    return lines;
  }

  function can3d() {
    return !state.no3d && typeof Graph3DView === 'object' && Graph3DView.isSupported();
  }

  function toolbarButton(action, label, active) {
    return '<button type="button" class="ghost-button ghost-button-compact' + (active ? ' is-active' : '') + '" data-view-action="' + action + '">' + label + '</button>';
  }

  function renderToolbar(key) {
    const host = document.querySelector('.graph-view-toolbar[data-view="' + key + '"]');
    if (!host) return;
    const view = state.view[key];
    host.innerHTML = [
      toolbarButton('nodeLabels', view.nodeLabels ? '隐藏节点标签' : '显示节点标签', false),
      toolbarButton('edgeLabels', view.edgeLabels ? '隐藏连线标签' : '显示连线标签', false),
      can3d()
        ? toolbarButton('mode', view.mode === '3d' ? '切回 2D' : '切到 3D', view.mode === '3d')
        : '<button type="button" class="ghost-button ghost-button-compact" disabled>3D 不可用</button>'
    ].join('');
  }

  function applyLabelClasses(key) {
    const view = state.view[key];
    VIEW_HOSTS[key].classList.toggle('is-node-labels-hidden', !view.nodeLabels);
    VIEW_HOSTS[key].classList.toggle('is-edge-labels-hidden', !view.edgeLabels);
  }

  function destroyView3d(key) {
    if (state.renderers3d[key]) {
      state.renderers3d[key].destroy();
      state.renderers3d[key] = null;
    }
  }

  function renderView3d(key, height, data, options) {
    const host = VIEW_HOSTS[key];
    const seq = ++state.viewSeq[key];
    const existing = state.renderers3d[key];
    if (existing && existing.isAttached()) {
      existing.resize(height);
      existing.render(data);
      return;
    }
    destroyView3d(key);
    host.innerHTML = '<div class="dynamic-graph-empty" style="height:' + height + 'px">正在加载 3D 图谱...</div>';
    Graph3DView.load().then(function () {
      if (seq !== state.viewSeq[key] || state.view[key].mode !== '3d') return;
      host.innerHTML = '';
      const stage = document.createElement('div');
      host.appendChild(stage);
      const renderer = Graph3DView.create(stage, Object.assign({
        height: height,
        showNodeLabels: state.view[key].nodeLabels,
        showEdgeLabels: state.view[key].edgeLabels
      }, options));
      state.renderers3d[key] = renderer;
      renderer.render(data);
      if (key === 'map') renderer.setActive(state.clusterId);
    }).catch(function () {
      if (seq !== state.viewSeq[key]) return;
      state.no3d = true;
      state.view[key].mode = '2d';
      renderToolbar('map');
      renderToolbar('graph');
      if (key === 'map') renderClusterMap();
      else renderClusterGraph();
    });
  }

  function toggleView(key, action) {
    const view = state.view[key];
    if (action === 'mode') {
      view.mode = view.mode === '3d' ? '2d' : '3d';
      renderToolbar(key);
      if (key === 'map') renderClusterMap();
      else renderClusterGraph();
      return;
    }
    view[action] = !view[action];
    renderToolbar(key);
    applyLabelClasses(key);
    const renderer = state.renderers3d[key];
    if (!renderer) return;
    if (action === 'nodeLabels') renderer.setNodeLabelsVisible(view.nodeLabels);
    else renderer.setEdgeLabelsVisible(view.edgeLabels);
  }

  function mapSize() {
    const width = Math.max(300, $map.clientWidth || 640);
    return { width: width, height: Math.max(360, Math.min(560, width * 0.72)) };
  }

  function graphHeight(graph) {
    return Math.max(360, Math.min(520, 160 + graph.nodes.length * 16));
  }

  function clusterMap3dData() {
    const map = state.map;
    const ids = new Set(map.clusters.map(function (cluster) { return cluster.cluster_id; }));
    return {
      nodes: map.clusters.map(function (cluster) {
        return {
          id: cluster.cluster_id,
          name: cluster.name,
          articles: cluster.size.articles,
          val: Math.pow(cluster.size.articles, 1.5),
          color: CATEGORY_COLORS[cluster.dominant_category] || '#475569'
        };
      }),
      links: (map.links || []).filter(function (link) { return ids.has(link.source) && ids.has(link.target); }).map(function (link) {
        return {
          source: link.source,
          target: link.target,
          label: (link.shared_entities || [])[0] || '',
          title: '共同实体：' + (link.shared_entities || []).join('、'),
          width: 0.6 + Math.min(3, link.weight / 4)
        };
      })
    };
  }

  function clusterMap3dOptions() {
    return {
      nodeRelSize: 5,
      charge: -180,
      linkDistance: 80,
      nodeText: function (node, showNames) { return showNames ? node.articles + ' · ' + node.name : String(node.articles); },
      nodeTitle: function (node) { return node.name + ' · ' + node.articles + ' 篇'; },
      linkTitle: function (link) { return link.title; },
      onNodeClick: function (node) { selectCluster(node.id); }
    };
  }

  function clusterGraph3dData(graph) {
    return {
      nodes: graph.nodes.map(function (node) {
        return { id: node.id, label: node.label, type: node.type, val: 1 + Math.min(7, node.degree || 0), color: ENTITY_COLORS[node.type] || '#94a3b8' };
      }),
      links: graph.edges.map(function (edge) {
        return { source: edge.source, target: edge.target, label: edge.label, title: edge.label + (edge.evidence ? '：' + edge.evidence : ''), width: 0.8 };
      })
    };
  }

  function clusterGraph3dOptions() {
    return {
      arrows: true,
      nodeRelSize: 3.6,
      charge: -90,
      linkDistance: 50,
      nodeText: function (node, showNames) {
        if (!showNames) return '';
        return node.label.length > 16 ? node.label.slice(0, 16) + '…' : node.label;
      },
      nodeTitle: function (node) { return node.label + '（' + node.type + '）'; },
      linkTitle: function (link) { return link.title; }
    };
  }

  function stopMapSimulation() {
    if (state.mapSimulation) {
      state.mapSimulation.stop();
      state.mapSimulation = null;
    }
  }

  function reflowGraphs() {
    if (!state.map) return;
    if (state.renderers3d.map) state.renderers3d.map.resize(mapSize().height);
    else renderClusterMap();
    const cluster = clusterById(state.clusterId);
    if (state.renderers3d.graph && cluster && cluster.graph) state.renderers3d.graph.resize(graphHeight(cluster.graph));
    else renderClusterGraph();
  }

  function renderMapMeta() {
    const map = state.map;
    const named = map.clusters.filter(function (cluster) { return cluster.name_source === 'llm'; }).length;
    $meta.textContent = map.clusters.length + ' 个知识簇 · 聚类窗口 ' + map.window.start + ' 至 ' + map.window.end +
      ' · 数据截至 ' + map.as_of + ' · LLM 命名 ' + named + '/' + map.clusters.length;
  }

  function renderClusterMap() {
    const map = state.map;
    stopMapSimulation();
    applyLabelClasses('map');
    if (typeof d3 !== 'object' || !map.clusters.length) {
      destroyView3d('map');
      $map.innerHTML = '<div class="dynamic-graph-empty">当前窗口内还没有形成知识簇。</div>';
      return;
    }
    const size = mapSize();
    if (state.view.map.mode === '3d') {
      renderView3d('map', size.height, clusterMap3dData(), clusterMap3dOptions());
      return;
    }
    destroyView3d('map');
    $map.innerHTML = '';
    const width = size.width;
    const height = size.height;
    const maxArticles = d3.max(map.clusters, function (cluster) { return cluster.size.articles; }) || 1;
    const radius = d3.scaleSqrt().domain([1, maxArticles]).range([Math.min(22, width / 28), Math.min(54, width / 12)]);
    const nodes = map.clusters.map(function (cluster) {
      return { id: cluster.cluster_id, cluster: cluster, r: radius(cluster.size.articles) };
    });
    const nodeIds = new Set(nodes.map(function (node) { return node.id; }));
    const links = (map.links || []).filter(function (link) { return nodeIds.has(link.source) && nodeIds.has(link.target); }).map(function (link) {
      return Object.assign({}, link);
    });
    const simulation = d3.forceSimulation(nodes)
      .force('charge', d3.forceManyBody().strength(-520))
      .force('link', d3.forceLink(links).id(function (node) { return node.id; }).distance(function (link) { return 150 - Math.min(60, link.weight * 4); }).strength(0.35))
      .force('collide', d3.forceCollide().radius(function (node) { return node.r + (width < 640 ? 22 : 34); }))
      .force('x', d3.forceX(width / 2).strength(0.06))
      .force('y', d3.forceY(height / 2).strength(0.09))
      .stop();
    for (let tick = 0; tick < 320; tick += 1) simulation.tick();
    const labelHalfWidth = Math.min(66, width / 5);
    function clamp(node) {
      const halfWidth = Math.max(node.r, labelHalfWidth) + 6;
      node.x = Math.max(halfWidth, Math.min(width - halfWidth, node.x));
      node.y = Math.max(node.r + 20, Math.min(height - node.r - 36, node.y));
    }

    const svg = d3.select($map).append('svg').attr('class', 'km-svg').attr('width', width).attr('height', height).attr('viewBox', '0 0 ' + width + ' ' + height);
    const linkGroup = svg.append('g').attr('class', 'km-links');
    const linkLines = linkGroup.selectAll('line').data(links).enter().append('line')
      .attr('class', 'km-link')
      .attr('stroke-width', function (link) { return 1 + Math.min(5, link.weight / 4); });
    linkLines.append('title').text(function (link) {
      return '共同实体：' + (link.shared_entities || []).join('、') + ((link.relations || []).length ? '\n跨簇关系：' + link.relations.join('；') : '');
    });
    const linkLabels = linkGroup.selectAll('text').data(links).enter().append('text')
      .attr('class', 'km-link-label')
      .text(function (link) { return (link.shared_entities || [])[0] || ''; });

    const nodeGroups = svg.append('g').selectAll('g').data(nodes).enter().append('g')
      .attr('class', function (node) { return 'km-node' + (node.id === state.clusterId ? ' is-active' : '') + (node.cluster.name_source === 'llm' ? '' : ' is-fallback'); })
      .attr('tabindex', 0)
      .attr('role', 'button')
      .attr('aria-label', function (node) { return node.cluster.name; })
      .on('click', function (event, node) { selectCluster(node.id); })
      .on('keydown', function (event, node) {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          selectCluster(node.id);
        }
      });
    nodeGroups.append('circle')
      .attr('r', function (node) { return node.r; })
      .attr('fill', function (node) { return CATEGORY_COLORS[node.cluster.dominant_category] || '#475569'; });
    nodeGroups.append('text').attr('class', 'km-node-count').attr('y', 5).text(function (node) { return node.cluster.size.articles; });
    nodeGroups.each(function (node) {
      const lines = wrapLabel(node.cluster.name, 10, 2);
      const text = d3.select(this).append('text').attr('class', 'km-node-label').attr('y', node.r + 15);
      lines.forEach(function (line, index) {
        text.append('tspan').attr('x', 0).attr('dy', index === 0 ? 0 : 14).text(line);
      });
    });

    function draw() {
      nodes.forEach(clamp);
      linkLines.attr('x1', function (link) { return link.source.x; }).attr('y1', function (link) { return link.source.y; })
        .attr('x2', function (link) { return link.target.x; }).attr('y2', function (link) { return link.target.y; });
      linkLabels.attr('x', function (link) { return (link.source.x + link.target.x) / 2; })
        .attr('y', function (link) { return (link.source.y + link.target.y) / 2; });
      nodeGroups.attr('transform', function (node) { return 'translate(' + node.x + ',' + node.y + ')'; });
    }
    draw();
    nodeGroups.call(d3.drag()
      .on('start', function (event, node) {
        if (!event.active) simulation.alphaTarget(0.2).restart();
        node.fx = node.x;
        node.fy = node.y;
      })
      .on('drag', function (event, node) {
        node.fx = event.x;
        node.fy = event.y;
      })
      .on('end', function (event, node) {
        if (!event.active) simulation.alphaTarget(0);
        node.fx = null;
        node.fy = null;
      }));
    simulation.on('tick', draw);
    state.mapSimulation = simulation;
  }

  function renderChips() {
    $chips.innerHTML = state.map.clusters.map(function (cluster) {
      const color = CATEGORY_COLORS[cluster.dominant_category] || '#475569';
      return '<button type="button" class="chip km-chip' + (cluster.cluster_id === state.clusterId ? ' active' : '') + '" data-cluster="' + escapeHtml(cluster.cluster_id) + '">' +
        '<i class="km-chip-dot" style="background:' + color + '"></i>' + escapeHtml(cluster.name) + ' · ' + cluster.size.articles + '</button>';
    }).join('');
  }

  function relatedThemes(clusterId) {
    if (!state.report || !state.map || state.report.date !== state.map.map_date) return [];
    return (state.report.themes || []).filter(function (theme) {
      return (theme.related_clusters || []).some(function (entry) { return entry.cluster_id === clusterId; });
    });
  }

  function renderClusterDetail() {
    const cluster = clusterById(state.clusterId);
    if (!cluster) {
      $detail.innerHTML = '<div class="term-placeholder">点击左侧的知识簇查看综合结论与证据。</div>';
      return;
    }
    const themes = relatedThemes(cluster.cluster_id);
    const newUnits = cluster.new_units || [];
    $detail.innerHTML = [
      '<div class="km-detail-kicker">',
      '<span class="km-cat" style="background:', CATEGORY_COLORS[cluster.dominant_category] || '#475569', '">', escapeHtml(cluster.dominant_category || '综合'), '</span>',
      cluster.name_source === 'llm' ? '<span class="topic-badge">LLM 命名</span>' : '<span class="topic-badge topic-badge-wait">待周报命名（暂用代表事件）</span>',
      '</div>',
      '<h3>', escapeHtml(cluster.name), '</h3>',
      '<div class="km-detail-stats">', escapeHtml(cluster.date_range.start), ' 至 ', escapeHtml(cluster.date_range.end), ' · ', String(cluster.size.articles), ' 篇（论文 ', String(cluster.size.papers), '）· ', String(cluster.size.units), ' 个知识单元</div>',
      cluster.conclusion ? '<p class="km-conclusion">' + escapeHtml(cluster.conclusion) + '</p>' : '<p class="term-placeholder">综合结论会在下一次周一任务中由 LLM 生成。</p>',
      cluster.watch ? '<p class="km-watch"><strong>接下来看</strong>：' + escapeHtml(cluster.watch) + '</p>' : '',
      '<div class="km-section"><h4>关键证据</h4><ol class="km-evidence">', (cluster.key_evidence || []).map(evidenceItem).join(''), '</ol></div>',
      newUnits.length ? '<div class="km-section"><h4>地图日之后新挂上的知识（' + newUnits.length + '）</h4><ul class="km-evidence">' + newUnits.slice(0, 8).map(function (unit) {
        return evidenceItem({ article_id: unit.article_id, title: unit.label, date: unit.date, kind: unit.kind });
      }).join('') + '</ul></div>' : '',
      (cluster.related_topics || []).length ? '<div class="km-section"><h4>相关技术线索</h4><div class="km-links-row">' + cluster.related_topics.map(function (topic) {
        return '<a class="chip" href="clues.html?topic=' + encodeURIComponent(topic.topic_id) + '">' + escapeHtml(topic.title) + ' · ' + topic.shared + '</a>';
      }).join('') + '</div></div>' : '',
      themes.length ? '<div class="km-section"><h4>周报里的相关判断</h4><ul class="km-theme-refs">' + themes.map(function (theme) {
        return '<li><a href="#theme-' + theme.theme_index + '">' + escapeHtml(theme.title) + '</a></li>';
      }).join('') + '</ul></div>' : '',
      '<details class="km-section km-units"><summary>全部知识单元（', String((cluster.units || []).length), '）</summary><ul>',
      (cluster.units || []).map(function (unit) {
        return '<li><span class="branch-date">' + escapeHtml(unit.date) + '</span><a href="' + detailLink(unit.article_id) + '">' + escapeHtml(unit.label) + '</a></li>';
      }).join(''),
      '</ul></details>'
    ].join('');
  }

  function renderClusterGraph() {
    const cluster = clusterById(state.clusterId);
    if (state.graphSimulation) {
      state.graphSimulation.stop();
      state.graphSimulation = null;
    }
    applyLabelClasses('graph');
    if (!cluster) {
      destroyView3d('graph');
      $graph.innerHTML = '';
      $graphTitle.textContent = '簇内显式关系';
      $graphMeta.textContent = '';
      return;
    }
    $graphTitle.textContent = '簇内显式关系：' + cluster.name;
    const graph = cluster.graph || { nodes: [], edges: [] };
    $graphMeta.textContent = graph.nodes.length + ' 个实体 · ' + graph.edges.length + ' 条关系（只含抽取出的显式关系，不含文章/来源/分类节点）';
    if (!graph.nodes.length || typeof d3 !== 'object') {
      destroyView3d('graph');
      $graph.innerHTML = '<div class="dynamic-graph-empty">这个簇的文章还没有可用的显式关系。</div>';
      return;
    }
    const height = graphHeight(graph);
    if (state.view.graph.mode === '3d') {
      renderView3d('graph', height, clusterGraph3dData(graph), clusterGraph3dOptions());
      return;
    }
    destroyView3d('graph');
    $graph.innerHTML = '';
    const width = Math.max(300, $graph.clientWidth || 900);
    const nodes = graph.nodes.map(function (node) { return Object.assign({}, node); });
    const edges = graph.edges.map(function (edge) { return Object.assign({}, edge); });
    const simulation = d3.forceSimulation(nodes)
      .force('link', d3.forceLink(edges).id(function (node) { return node.id; }).distance(110).strength(0.5))
      .force('charge', d3.forceManyBody().strength(-340))
      .force('collide', d3.forceCollide().radius(36))
      .force('x', d3.forceX(width / 2).strength(0.05))
      .force('y', d3.forceY(height / 2).strength(0.08))
      .stop();
    for (let tick = 0; tick < 260; tick += 1) simulation.tick();

    const svg = d3.select($graph).append('svg').attr('class', 'km-graph-svg').attr('width', width).attr('height', height).attr('viewBox', '0 0 ' + width + ' ' + height);
    svg.append('defs').append('marker').attr('id', 'km-arrow').attr('viewBox', '0 -5 10 10').attr('refX', 19).attr('refY', 0)
      .attr('markerWidth', 7).attr('markerHeight', 7).attr('orient', 'auto')
      .append('path').attr('d', 'M0,-5L10,0L0,5').attr('class', 'km-arrow');
    const viewport = svg.append('g');
    svg.call(d3.zoom().scaleExtent([0.4, 3]).on('zoom', function (event) { viewport.attr('transform', event.transform); }));

    const edgeLines = viewport.append('g').selectAll('line').data(edges).enter().append('line').attr('class', 'km-edge').attr('marker-end', 'url(#km-arrow)');
    edgeLines.append('title').text(function (edge) { return edge.label + (edge.evidence ? '：' + edge.evidence : ''); });
    const edgeLabels = viewport.append('g').selectAll('text').data(edges).enter().append('text').attr('class', 'km-edge-label').text(function (edge) { return edge.label; });
    const nodeGroups = viewport.append('g').selectAll('g').data(nodes).enter().append('g').attr('class', 'km-entity');
    nodeGroups.append('circle').attr('r', function (node) { return 7 + Math.min(7, node.degree); })
      .attr('fill', function (node) { return ENTITY_COLORS[node.type] || '#94a3b8'; });
    nodeGroups.append('text').attr('class', 'km-entity-label').attr('x', 12).attr('y', 4).text(function (node) {
      return node.label.length > 16 ? node.label.slice(0, 16) + '…' : node.label;
    });
    nodeGroups.append('title').text(function (node) { return node.label + '（' + node.type + '）'; });

    function draw() {
      edgeLines.attr('x1', function (edge) { return edge.source.x; }).attr('y1', function (edge) { return edge.source.y; })
        .attr('x2', function (edge) { return edge.target.x; }).attr('y2', function (edge) { return edge.target.y; });
      edgeLabels.attr('x', function (edge) { return (edge.source.x + edge.target.x) / 2; }).attr('y', function (edge) { return (edge.source.y + edge.target.y) / 2 - 3; });
      nodeGroups.attr('transform', function (node) { return 'translate(' + node.x + ',' + node.y + ')'; });
    }
    draw();
    nodeGroups.call(d3.drag()
      .on('start', function (event, node) {
        if (!event.active) simulation.alphaTarget(0.2).restart();
        node.fx = node.x;
        node.fy = node.y;
      })
      .on('drag', function (event, node) {
        node.fx = event.x;
        node.fy = event.y;
      })
      .on('end', function (event, node) {
        if (!event.active) simulation.alphaTarget(0);
        node.fx = null;
        node.fy = null;
      }));
    simulation.on('tick', draw);
    state.graphSimulation = simulation;
  }

  function renderUnassigned() {
    const entries = (state.map && state.map.unassigned_new) || [];
    $unassigned.innerHTML = entries.length
      ? '<details><summary>地图日之后、还没归入任何簇的新知识（' + entries.length + '），下周重新聚类时再归位</summary><ul class="km-evidence">' +
        entries.map(function (entry) { return evidenceItem({ article_id: entry.article_id, title: entry.label, date: entry.date, kind: entry.kind }); }).join('') + '</ul></details>'
      : '';
  }

  function selectCluster(clusterId) {
    state.clusterId = clusterId;
    syncUrl();
    d3.select($map).selectAll('g.km-node').classed('is-active', function (node) { return node.id === clusterId; });
    if (state.renderers3d.map) state.renderers3d.map.setActive(clusterId);
    renderChips();
    renderClusterDetail();
    renderClusterGraph();
  }

  function renderMap() {
    renderToolbar('map');
    renderToolbar('graph');
    renderMapMeta();
    renderClusterMap();
    renderChips();
    renderClusterDetail();
    renderClusterGraph();
    renderUnassigned();
  }

  function populateWeeks() {
    const weeks = state.manifest.weeks || [];
    $weekSelect.innerHTML = weeks.map(function (week) {
      return '<option value="' + escapeHtml(week.date) + '">' + escapeHtml(week.week) + '（截至 ' + escapeHtml(week.date) + '）</option>';
    }).join('');
  }

  function renderReport() {
    const report = state.report;
    const overview = report.overview || {};
    $weekSummary.textContent = report.week + ' · ' + report.window.start + ' 至 ' + report.window.end + ' · ' + (report.themes || []).length + ' 个主题';
    $weekMeta.textContent = report.date === (state.map && state.map.map_date) ? '与上方知识簇地图同一周' : '知识簇地图对应 ' + ((state.map && state.map.map_date) || '-') + ' 这一周';
    $overview.innerHTML = [
      '<div class="report-headline">', escapeHtml(overview.headline || ''), '</div>',
      '<p class="report-summary">', escapeHtml(overview.summary || ''), '</p>',
      (overview.key_observations || []).length ? '<ul class="report-observations">' + overview.key_observations.map(function (item) {
        return '<li>' + escapeHtml(item) + '</li>';
      }).join('') + '</ul>' : ''
    ].join('');
    $themes.innerHTML = (report.themes || []).map(function (theme) {
      const clusters = (theme.related_clusters || []).map(function (entry) {
        return '<button type="button" class="chip" data-cluster="' + escapeHtml(entry.cluster_id) + '">知识簇：' + escapeHtml(entry.name) + '</button>';
      }).join('');
      return [
        '<article class="panel theme-card" id="theme-', String(theme.theme_index), '">',
        '<div class="panel-head theme-card-head"><div>',
        '<div class="theme-kicker">主题 ', String(theme.theme_index), theme.dominant_category ? ' · ' + escapeHtml(theme.dominant_category) : '', '</div>',
        '<h2>', escapeHtml(theme.title), '</h2>',
        '</div></div>',
        '<div class="theme-report">',
        theme.summary ? '<section class="theme-report-section"><h3>发生了什么</h3><p class="theme-summary">' + escapeHtml(theme.summary) + '</p></section>' : '',
        theme.conclusion ? '<section class="theme-report-section"><h3>串起来看</h3><div class="theme-conclusion">' + escapeHtml(theme.conclusion) + '</div></section>' : '',
        '</div>',
        (theme.trend_signals || []).length ? '<div class="theme-signal-list">' + theme.trend_signals.map(function (signal) {
          return '<span class="match-badge">' + escapeHtml(signal) + '</span>';
        }).join('') + '</div>' : '',
        clusters ? '<div class="km-links-row theme-clusters">' + clusters + '</div>' : '',
        '<details class="theme-evidence"><summary>证据新闻（', String((theme.evidence || []).length), '）</summary><ol class="km-evidence">',
        (theme.evidence || []).map(evidenceItem).join(''),
        '</ol></details>',
        '</article>'
      ].join('');
    }).join('');
    if (state.map) renderClusterDetail();
  }

  function loadWeek(week) {
    state.week = week;
    syncUrl();
    $weekSummary.textContent = '正在加载 ' + week + ' 的周报...';
    return fetchJson('insights/weekly/' + encodeURIComponent(week) + '.json').then(function (report) {
      state.report = report;
      renderReport();
    }).catch(function () {
      $weekSummary.textContent = '周报加载失败，请检查 insights/weekly/ 静态产物。';
    });
  }

  function initEvents() {
    $weekSelect.addEventListener('change', function () {
      if ($weekSelect.value) loadWeek($weekSelect.value);
    });
    document.addEventListener('click', function (event) {
      const target = event.target.closest('[data-cluster]');
      if (!target || !state.map) return;
      selectCluster(target.getAttribute('data-cluster'));
      if (!$mapPanel.contains(target)) $mapPanel.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
    document.addEventListener('click', function (event) {
      const button = event.target.closest('[data-view-action]');
      const toolbar = button && button.closest('.graph-view-toolbar');
      if (!toolbar || !state.map) return;
      toggleView(toolbar.getAttribute('data-view'), button.getAttribute('data-view-action'));
    });
    AnalysisUtils.bindFullscreenToggle(document.getElementById('km-fullscreen'), $mapPanel, {
      onChange: function () {
        window.requestAnimationFrame(reflowGraphs);
      }
    });
    window.addEventListener('resize', function () {
      window.clearTimeout(state.resizeTimer);
      state.resizeTimer = window.setTimeout(reflowGraphs, 180);
    });
  }

  function init() {
    const params = new URLSearchParams(window.location.search);
    const weeks = (state.manifest.weeks || []).map(function (week) { return week.date; });
    initEvents();
    populateWeeks();
    const requestedWeek = params.get('week') || params.get('date') || '';
    const week = weeks.indexOf(requestedWeek) !== -1 ? requestedWeek : (weeks.filter(function (date) { return date <= requestedWeek; })[0] || state.manifest.latest_week || weeks[0] || '');
    if (week) {
      $weekSelect.value = week;
      loadWeek(week);
    } else {
      $weekSummary.textContent = '还没有周报（每周一由 LLM 生成）。';
    }

    const mapFile = (state.manifest.map && state.manifest.map.file) || 'knowledge-map.json';
    fetchJson('insights/' + mapFile).then(function (map) {
      state.map = map;
      const requestedCluster = params.get('cluster');
      state.clusterId = clusterById(requestedCluster) ? requestedCluster : ((map.clusters[0] && map.clusters[0].cluster_id) || '');
      renderMap();
      if (state.report) renderReport();
    }).catch(function () {
      $detail.innerHTML = '<div class="term-placeholder">知识簇地图加载失败，请检查 insights/knowledge-map.json。</div>';
      if (!week) {
        $empty.classList.remove('hidden');
        $empty.textContent = '当前还没有可展示的洞察。';
      }
    });
  }

  document.addEventListener('DOMContentLoaded', init);
})();
