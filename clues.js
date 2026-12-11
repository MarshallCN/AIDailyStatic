(function () {
  const RANGE_PRESETS = [
    { id: 'all', label: '全部', months: 0 },
    { id: '6m', label: '近 6 个月', months: 6 },
    { id: '3m', label: '近 3 个月', months: 3 }
  ];
  const KIND_LABEL = { news: '新闻', paper: '论文' };
  const MILESTONE_MARKS = '①②③④⑤⑥⑦⑧⑨⑩⑪⑫';
  const LAYOUT = {
    rootX: 26,
    branchX: 132,
    itemsX: 176,
    rightPad: 28,
    laneTop: 26,
    rowGap: 22,
    laneGap: 16,
    minGap: 16,
    maxRows: 4,
    axisHeight: 34
  };
  const BRANCH_LIST = {
    itemsPerPage: 10,
    blocksPerPage: 6,
    loadThreshold: 48
  };

  const state = {
    manifest: window.CLUE_MANIFEST || { topics: [] },
    activeId: '',
    payload: null,
    range: 'all',
    selectedId: '',
    loadSeq: 0,
    resizeTimer: 0,
    zoom: null,
    branchGroups: [],
    branchBlocksShown: 0,
    branchObserver: null
  };

  const $picker = document.getElementById('topic-picker');
  const $head = document.getElementById('topic-head');
  const $range = document.getElementById('tree-range');
  const $canvas = document.getElementById('tree-canvas');
  const $detail = document.getElementById('tree-detail');
  const $branches = document.getElementById('branch-list');
  const $branchMeta = document.getElementById('branch-meta');
  const $treePanel = document.getElementById('tree-panel');
  const $empty = document.getElementById('clue-empty');

  function escapeHtml(value) {
    return AnalysisUtils.escapeHtml(value);
  }

  function currentPage() {
    return 'clues.html?topic=' + encodeURIComponent(state.activeId);
  }

  function detailLink(articleId) {
    return AnalysisUtils.buildDetailLink({ id: articleId }, currentPage());
  }

  function externalUrl(url) {
    return /^https?:\/\//i.test(url || '') ? url : '';
  }

  function parseDay(value) {
    const parts = String(value || '').split('-').map(Number);
    return new Date(parts[0], (parts[1] || 1) - 1, parts[2] || 1);
  }

  function shiftDays(date, days) {
    const next = new Date(date.getTime());
    next.setDate(next.getDate() + days);
    return next;
  }

  function topicsInManifest() {
    return Array.isArray(state.manifest.topics) ? state.manifest.topics : [];
  }

  function requestedTopic() {
    return new URLSearchParams(window.location.search).get('topic') || '';
  }

  function syncUrl() {
    const url = new URL(window.location.href);
    url.searchParams.set('topic', state.activeId);
    window.history.replaceState(null, '', url.pathname + url.search + url.hash);
  }

  function loadTopic(topicId) {
    const version = encodeURIComponent(state.manifest.version || String(Date.now()));
    return fetch('clues/' + encodeURIComponent(topicId) + '.json?v=' + version, { cache: 'no-store' }).then(function (response) {
      if (!response.ok) {
        throw new Error('HTTP ' + response.status);
      }
      return response.json();
    });
  }

  function renderPicker() {
    const topics = topicsInManifest();
    $picker.innerHTML = topics.map(function (topic) {
      const badges = [];
      if (topic.status !== 'ok') {
        badges.push('<span class="topic-badge topic-badge-wait">内容积累中</span>');
      }
      if (topic.added_by === 'hermes') {
        badges.push('<span class="topic-badge topic-badge-hermes">Hermes ' + escapeHtml(topic.added_at.slice(0, 7)) + ' 添加</span>');
      }
      const span = topic.first_date ? topic.first_date.slice(0, 7) + ' → ' + topic.last_date.slice(0, 7) : '暂无内容';
      return [
        '<button type="button" class="topic-card', topic.id === state.activeId ? ' is-active' : '', '" data-topic="', escapeHtml(topic.id), '">',
        '<span class="topic-card-title">', escapeHtml(topic.title), '</span>',
        '<span class="topic-card-sub">', escapeHtml(topic.title_en || ''), '</span>',
        '<span class="topic-card-meta">', String(topic.items), ' 条 · 新闻 ', String(topic.news), ' · 论文 ', String(topic.papers), '</span>',
        '<span class="topic-card-span">', escapeHtml(span), '</span>',
        badges.length ? '<span class="topic-card-badges">' + badges.join('') + '</span>' : '',
        '</button>'
      ].join('');
    }).join('');
  }

  function renderRange() {
    $range.innerHTML = RANGE_PRESETS.map(function (preset) {
      return '<button type="button" class="chip' + (preset.id === state.range ? ' active' : '') + '" data-range="' + preset.id + '">' + preset.label + '</button>';
    }).join('');
  }

  function itemMap(payload) {
    const map = new Map();
    (payload.items || []).forEach(function (item) {
      map.set(item.article_id, item);
    });
    return map;
  }

  function milestoneList(payload) {
    const items = itemMap(payload);
    return ((payload.summary && payload.summary.milestones) || [])
      .filter(function (entry) { return items.has(entry.article_id); })
      .map(function (entry) { return { article_id: entry.article_id, note: entry.note, date: items.get(entry.article_id).date }; })
      .sort(function (a, b) { return a.date.localeCompare(b.date) || a.article_id.localeCompare(b.article_id); })
      .map(function (entry, index) { return Object.assign(entry, { mark: MILESTONE_MARKS.charAt(index) || String(index + 1) }); });
  }

  function milestoneMap(payload) {
    const map = new Map();
    milestoneList(payload).forEach(function (entry) {
      map.set(entry.article_id, entry);
    });
    return map;
  }

  function branchTitle(payload, branchId) {
    const branch = (payload.branches || []).find(function (entry) { return entry.id === branchId; });
    return branch ? branch.title : branchId;
  }

  function renderHead(payload) {
    const topic = payload.topic || {};
    const stats = payload.stats || {};
    const summary = payload.summary;
    const minItems = state.manifest.min_items || 4;
    const badges = [
      '<span class="match-badge">' + String(stats.items || 0) + ' 条</span>',
      '<span class="match-badge">新闻 ' + String(stats.news || 0) + ' · 论文 ' + String(stats.papers || 0) + '</span>',
      stats.first_date ? '<span class="match-badge">' + escapeHtml(stats.first_date) + ' → ' + escapeHtml(stats.last_date) + '</span>' : '',
      topic.added_by === 'hermes'
        ? '<span class="topic-badge topic-badge-hermes">Hermes 于 ' + escapeHtml(topic.added_at) + ' 自动添加</span>'
        : '<span class="topic-badge">用户预置 · ' + escapeHtml(topic.added_at || '') + '</span>'
    ].join('');

    let summaryHtml;
    if (payload.status !== 'ok') {
      summaryHtml = '<div class="topic-summary topic-summary-wait"><strong>内容积累中</strong>：目前只匹配到 ' + String(stats.items || 0) +
        ' 条相关新闻或论文（满 ' + String(minItems) + ' 条后生成趋势总结）。已有内容仍会挂在下面的时间树上，新内容每天自动加入。</div>';
    } else if (!summary) {
      summaryHtml = '<div class="topic-summary topic-summary-wait">趋势总结将在下一次周一任务中由 LLM 生成；时间树和分支已按每天的新内容更新。</div>';
    } else {
      const evidence = (summary.evidence || []).map(function (entry) {
        return '<li><a href="' + detailLink(entry.article_id) + '">' + escapeHtml(entry.date) + ' · ' + escapeHtml(KIND_LABEL[entry.kind] || '') + ' · ' + escapeHtml(entry.title) + '</a></li>';
      }).join('');
      const staleNote = summary.new_items_since
        ? '；之后又挂上 ' + String(summary.new_items_since) + ' 条新内容，下次周一刷新'
        : '';
      summaryHtml = [
        '<div class="topic-summary">',
        '<div class="topic-summary-label">技术线索</div>',
        '<p>', escapeHtml(summary.text), '</p>',
        '<div class="topic-summary-meta">LLM 总结于 ', escapeHtml(summary.generated_at || '-'), '，覆盖至 ', escapeHtml(summary.covers_until || '-'), escapeHtml(staleNote), '</div>',
        evidence ? '<details class="topic-summary-evidence"><summary>依据的 ' + String((summary.evidence || []).length) + ' 条新闻与论文</summary><ol>' + evidence + '</ol></details>' : '',
        '</div>'
      ].join('');
    }

    let reasonHtml = '';
    if (topic.added_by === 'hermes' && topic.reason) {
      const gate = topic.evidence || {};
      reasonHtml = '<div class="topic-reason"><strong>为什么加这个主题</strong>：' + escapeHtml(topic.reason) +
        (gate.items ? '<span class="topic-reason-gate">门槛统计：近 90 天 ' + String(gate.items) + ' 条（论文 ' + String(gate.papers) + '），' + String(gate.weeks) + ' 个自然周，' + String(gate.sources) + ' 个来源</span>' : '') +
        '</div>';
    }

    const milestones = milestoneList(payload).map(function (entry) {
      return '<li><span class="milestone-mark">' + escapeHtml(entry.mark) + '</span><button type="button" class="link-button" data-select="' +
        escapeHtml(entry.article_id) + '">' + escapeHtml(entry.date) + '</button> ' + escapeHtml(entry.note) + '</li>';
    }).join('');

    $head.innerHTML = [
      '<div class="topic-head-top">',
      '<div>',
      '<h2>', escapeHtml(topic.title || ''), ' <span class="topic-head-en">', escapeHtml(topic.title_en || ''), '</span></h2>',
      '<p class="topic-desc">', escapeHtml(topic.description || ''), '</p>',
      '</div>',
      '<div class="topic-head-badges">', badges, '</div>',
      '</div>',
      reasonHtml,
      summaryHtml,
      milestones ? '<div class="topic-milestones"><div class="topic-summary-label">脉络节点</div><ul>' + milestones + '</ul></div>' : ''
    ].join('');
  }

  function rangeDomain(payload) {
    const stats = payload.stats || {};
    const latest = parseDay(state.manifest.latest_date || stats.last_date);
    let start = parseDay(stats.first_date || state.manifest.latest_date);
    let end = parseDay(stats.last_date || state.manifest.latest_date);
    const preset = RANGE_PRESETS.find(function (entry) { return entry.id === state.range; }) || RANGE_PRESETS[0];
    if (preset.months) {
      start = new Date(latest.getFullYear(), latest.getMonth() - preset.months, latest.getDate());
      end = latest;
    }
    if (end - start < 1000 * 60 * 60 * 24 * 30) {
      start = shiftDays(start, -20);
      end = shiftDays(end, 20);
    }
    return [shiftDays(start, -7), shiftDays(end, 7)];
  }

  function layoutLanes(payload, x) {
    const items = itemMap(payload);
    let top = LAYOUT.laneTop;
    return (payload.branches || []).map(function (branch) {
      const rowsLastX = [];
      const placed = (branch.item_ids || []).map(function (articleId) { return items.get(articleId); }).filter(Boolean).map(function (item) {
        const px = x(parseDay(item.date));
        let row = rowsLastX.findIndex(function (lastX) { return px - lastX >= LAYOUT.minGap; });
        if (row === -1) {
          if (rowsLastX.length < LAYOUT.maxRows) {
            row = rowsLastX.length;
          } else {
            row = rowsLastX.indexOf(Math.min.apply(null, rowsLastX));
          }
        }
        rowsLastX[row] = px;
        return { item: item, row: row };
      });
      const rows = Math.max(1, rowsLastX.length);
      const lane = { branch: branch, top: top, stemY: top + 32, placed: placed, height: 32 + rows * LAYOUT.rowGap };
      top += lane.height + LAYOUT.laneGap;
      return lane;
    });
  }

  function renderTree(payload) {
    $canvas.innerHTML = '';
    if (typeof d3 !== 'object') {
      $canvas.innerHTML = '<div class="dynamic-graph-empty">缺少 d3，无法绘制时间树。</div>';
      return;
    }
    const width = Math.max(340, $canvas.clientWidth || 960);
    const narrow = width < 640;
    LAYOUT.rootX = narrow ? 12 : 26;
    LAYOUT.branchX = narrow ? 52 : 132;
    LAYOUT.itemsX = narrow ? 80 : 176;
    LAYOUT.rightPad = narrow ? 16 : 28;
    const domain = rangeDomain(payload);
    const x = d3.scaleTime().domain(domain).range([LAYOUT.itemsX, width - LAYOUT.rightPad]);
    const lanes = layoutLanes(payload, x);
    const lanesBottom = lanes.length ? lanes[lanes.length - 1].top + lanes[lanes.length - 1].height : LAYOUT.laneTop + 40;
    const height = lanesBottom + LAYOUT.axisHeight;
    const milestones = milestoneMap(payload);
    const rootY = (LAYOUT.laneTop + lanesBottom) / 2;

    const svg = d3.select($canvas).append('svg')
      .attr('class', 'tree-svg')
      .attr('width', width)
      .attr('height', height)
      .attr('viewBox', '0 0 ' + width + ' ' + height);

    svg.append('defs').append('clipPath').attr('id', 'tree-clip')
      .append('rect').attr('x', LAYOUT.itemsX - 12).attr('y', 0).attr('width', width - LAYOUT.itemsX - LAYOUT.rightPad + 24).attr('height', height);

    const linkGen = d3.linkHorizontal().x(function (d) { return d[0]; }).y(function (d) { return d[1]; });
    const skeleton = svg.append('g').attr('class', 'tree-skeleton');
    lanes.forEach(function (lane) {
      skeleton.append('path').attr('class', 'tree-link').attr('d', linkGen({ source: [LAYOUT.rootX, rootY], target: [LAYOUT.branchX, lane.stemY] }));
      skeleton.append('text').attr('class', 'tree-branch-label').attr('x', LAYOUT.branchX + 10).attr('y', lane.top + 6)
        .text(lane.branch.title + '（' + lane.placed.length + '）');
      skeleton.append('circle').attr('class', 'tree-branch-node').attr('cx', LAYOUT.branchX).attr('cy', lane.stemY).attr('r', 5);
    });
    skeleton.append('circle').attr('class', 'tree-root-node').attr('cx', LAYOUT.rootX).attr('cy', rootY).attr('r', 9);

    const body = svg.append('g').attr('clip-path', 'url(#tree-clip)');
    const stems = body.append('g').attr('class', 'tree-stems');
    const nodesLayer = body.append('g').attr('class', 'tree-nodes');
    const axisLayer = svg.append('g').attr('class', 'tree-axis').attr('transform', 'translate(0,' + (lanesBottom + 6) + ')');

    const nodeData = [];
    lanes.forEach(function (lane) {
      lane.placed.forEach(function (entry) {
        nodeData.push({
          item: entry.item,
          lane: lane,
          y: lane.stemY + entry.row * LAYOUT.rowGap,
          milestone: milestones.has(entry.item.article_id)
        });
      });
    });

    const stemLines = stems.selectAll('line.tree-stem').data(lanes).enter().append('line').attr('class', 'tree-stem');
    const connectors = stems.selectAll('line.tree-connector').data(nodeData.filter(function (d) { return d.y !== d.lane.stemY; })).enter()
      .append('line').attr('class', 'tree-connector');
    const nodes = nodesLayer.selectAll('g.tree-node').data(nodeData).enter().append('g')
      .attr('class', function (d) {
        return 'tree-node tree-node-' + d.item.kind + (d.milestone ? ' is-milestone' : '') + (d.item.article_id === state.selectedId ? ' is-selected' : '');
      })
      .attr('tabindex', 0)
      .attr('role', 'button')
      .attr('aria-label', function (d) { return d.item.date + ' ' + d.item.title; })
      .on('click', function (event, d) { selectItem(d.item.article_id); })
      .on('keydown', function (event, d) {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          selectItem(d.item.article_id);
        }
      })
      .on('mouseenter', function (event, d) { showTooltip(event, d.item); })
      .on('mouseleave', hideTooltip);

    nodes.append('circle').attr('class', 'tree-node-halo').attr('r', function (d) { return d.milestone ? 12 : 0; });
    nodes.each(function (d) {
      const group = d3.select(this);
      const size = Math.min(9, 5 + (d.item.score || 0) / 4);
      if (d.item.kind === 'paper') {
        group.append('rect').attr('class', 'tree-node-shape').attr('x', -size).attr('y', -size).attr('width', size * 2).attr('height', size * 2).attr('rx', 3);
      } else {
        group.append('circle').attr('class', 'tree-node-shape').attr('r', size);
      }
    });
    nodes.filter(function (d) { return d.milestone; }).append('text').attr('class', 'tree-node-label').attr('y', -15)
      .text(function (d) { return milestones.get(d.item.article_id).mark; });

    function place(scale) {
      stemLines
        .attr('x1', LAYOUT.branchX).attr('x2', function (lane) {
          const last = lane.placed.length ? scale(parseDay(lane.placed[lane.placed.length - 1].item.date)) : LAYOUT.itemsX + 40;
          return Math.max(last, LAYOUT.itemsX + 40);
        })
        .attr('y1', function (lane) { return lane.stemY; }).attr('y2', function (lane) { return lane.stemY; });
      connectors
        .attr('x1', function (d) { return scale(parseDay(d.item.date)); }).attr('x2', function (d) { return scale(parseDay(d.item.date)); })
        .attr('y1', function (d) { return d.lane.stemY; }).attr('y2', function (d) { return d.y; });
      nodes.attr('transform', function (d) { return 'translate(' + scale(parseDay(d.item.date)) + ',' + d.y + ')'; });
      axisLayer.call(d3.axisBottom(scale).ticks(Math.max(3, Math.floor((width - LAYOUT.itemsX) / 90))).tickFormat(function (date) {
        return date.getDate() === 1 ? d3.timeFormat('%Y-%m')(date) : d3.timeFormat('%m-%d')(date);
      }));
    }
    place(x);

    state.zoom = d3.zoom()
      .scaleExtent([1, 24])
      .translateExtent([[LAYOUT.itemsX, 0], [width - LAYOUT.rightPad, height]])
      .extent([[LAYOUT.itemsX, 0], [width - LAYOUT.rightPad, height]])
      .on('zoom', function (event) {
        place(event.transform.rescaleX(x));
      });
    svg.call(state.zoom).on('dblclick.zoom', null);
  }

  let tooltip = null;
  function showTooltip(event, item) {
    if (!tooltip) {
      tooltip = document.createElement('div');
      tooltip.className = 'tree-tooltip';
      $canvas.appendChild(tooltip);
    }
    if (tooltip.parentNode !== $canvas) {
      $canvas.appendChild(tooltip);
    }
    tooltip.innerHTML = '<strong>' + escapeHtml(item.date) + ' · ' + escapeHtml(KIND_LABEL[item.kind] || '') + '</strong><br>' + escapeHtml(item.title);
    const rect = $canvas.getBoundingClientRect();
    tooltip.style.left = Math.min(rect.width - 260, Math.max(8, event.clientX - rect.left + 12)) + 'px';
    tooltip.style.top = Math.max(8, event.clientY - rect.top + 14) + 'px';
    tooltip.classList.add('is-visible');
  }

  function hideTooltip() {
    if (tooltip) {
      tooltip.classList.remove('is-visible');
    }
  }

  function renderDetail() {
    const payload = state.payload;
    const item = payload && itemMap(payload).get(state.selectedId);
    if (!item) {
      $detail.innerHTML = '<div class="term-placeholder">点击树上的节点查看这条新闻或论文的摘要。</div>';
      return;
    }
    const milestone = milestoneMap(payload).get(item.article_id);
    const url = externalUrl(item.url);
    $detail.innerHTML = [
      '<div class="tree-detail-meta">',
      '<span class="kind-badge kind-', escapeHtml(item.kind), '">', escapeHtml(KIND_LABEL[item.kind] || item.kind), '</span>',
      '<span>', escapeHtml(item.date), '</span>',
      '<span>', escapeHtml(item.source), '</span>',
      '<span class="tag">', escapeHtml(branchTitle(payload, item.branch)), '</span>',
      '</div>',
      '<h3><a href="', detailLink(item.article_id), '">', escapeHtml(item.title), '</a></h3>',
      milestone ? '<p class="tree-detail-note">脉络节点 ' + escapeHtml(milestone.mark) + '：' + escapeHtml(milestone.note) + '</p>' : '',
      '<p>', escapeHtml(item.summary), '</p>',
      '<div class="tree-detail-foot">',
      '<span class="tree-detail-matched">命中关键词：', escapeHtml((item.matched || []).map(function (term) { return term.replace(/^(cs:|re:)/, ''); }).join('、')), '</span>',
      '<span class="tree-detail-links"><a class="ghost-button ghost-button-compact" href="', detailLink(item.article_id), '">站内详情</a>',
      url ? ' <a class="ghost-button ghost-button-compact" href="' + escapeHtml(url) + '" target="_blank" rel="noopener">原文</a>' : '',
      '</span></div>'
    ].join('');
  }

  function branchItemHtml(item) {
    return '<li><span class="branch-date">' + escapeHtml(item.date) + '</span><span class="kind-badge kind-' + escapeHtml(item.kind) + '">' +
      escapeHtml(KIND_LABEL[item.kind] || '') + '</span><a href="' + detailLink(item.article_id) + '">' + escapeHtml(item.title) + '</a>' +
      ' <button type="button" class="link-button" data-select="' + escapeHtml(item.article_id) + '">在树上定位</button></li>';
  }

  function branchBlockHtml(group, index, notes) {
    const branch = group.branch;
    const total = group.entries.length;
    return [
      '<section class="branch-block">',
      '<h3>', escapeHtml(branch.title), ' <span class="branch-count">', String(total), '</span></h3>',
      notes[branch.id] ? '<p class="branch-note">' + escapeHtml(notes[branch.id]) + '</p>' : '',
      total
        ? '<ol class="branch-items" data-group="' + index + '" data-shown="0"></ol><div class="branch-foot" data-foot="' + index + '"></div>'
        : '<p class="term-placeholder">暂无内容，匹配到后会自动挂到这里。</p>',
      '</section>'
    ].join('');
  }

  function updateBranchFoot(list) {
    const index = list.getAttribute('data-group');
    const foot = $branches.querySelector('[data-foot="' + index + '"]');
    if (!foot) return;
    const total = state.branchGroups[Number(index)].entries.length;
    const shown = Number(list.getAttribute('data-shown'));
    if (total <= BRANCH_LIST.itemsPerPage) {
      foot.textContent = '';
    } else if (shown < total) {
      foot.textContent = '已显示 ' + shown + ' / ' + total + ' 条，在列表内向下滚动加载更多';
    } else {
      foot.textContent = '已全部显示 ' + total + ' 条';
    }
  }

  function appendBranchItems(list) {
    const group = state.branchGroups[Number(list.getAttribute('data-group'))];
    const shown = Number(list.getAttribute('data-shown'));
    const next = group ? group.entries.slice(shown, shown + BRANCH_LIST.itemsPerPage) : [];
    if (!next.length) return false;
    list.insertAdjacentHTML('beforeend', next.map(branchItemHtml).join(''));
    list.setAttribute('data-shown', String(shown + next.length));
    updateBranchFoot(list);
    return true;
  }

  // A list that does not overflow its max-height cannot be wheel-scrolled, so it would never ask for more.
  function fillBranchList(list) {
    while (list.scrollHeight <= list.clientHeight && appendBranchItems(list)) {
      // keep loading until the list scrolls or runs out of entries
    }
  }

  function appendBranchBlocks() {
    const notes = (state.payload && state.payload.summary && state.payload.summary.branch_notes) || {};
    const start = state.branchBlocksShown;
    const groups = state.branchGroups.slice(start, start + BRANCH_LIST.blocksPerPage);
    if (!groups.length) return false;
    $branches.insertAdjacentHTML('beforeend', groups.map(function (group, offset) {
      return branchBlockHtml(group, start + offset, notes);
    }).join(''));
    state.branchBlocksShown = start + groups.length;
    $branches.querySelectorAll('.branch-items[data-shown="0"]').forEach(function (list) {
      appendBranchItems(list);
      fillBranchList(list);
    });
    return true;
  }

  function watchBranchSentinel() {
    if (state.branchObserver) state.branchObserver.disconnect();
    state.branchObserver = null;
    if (state.branchBlocksShown >= state.branchGroups.length) return;
    if (!('IntersectionObserver' in window)) {
      while (appendBranchBlocks()) {
        // render every block when the browser cannot report scroll position
      }
      return;
    }
    const sentinel = document.createElement('div');
    sentinel.className = 'branch-sentinel';
    $branches.after(sentinel);
    state.branchObserver = new IntersectionObserver(function (records) {
      if (!records.some(function (record) { return record.isIntersecting; })) return;
      appendBranchBlocks();
      if (state.branchBlocksShown >= state.branchGroups.length) {
        state.branchObserver.disconnect();
        state.branchObserver = null;
        sentinel.remove();
      }
    }, { rootMargin: '0px 0px 200px 0px' });
    state.branchObserver.observe(sentinel);
  }

  function renderBranches(payload) {
    const items = itemMap(payload);
    state.branchGroups = (payload.branches || []).map(function (branch) {
      const entries = (branch.item_ids || []).map(function (articleId) { return items.get(articleId); }).filter(Boolean);
      entries.sort(function (left, right) { return String(right.date).localeCompare(String(left.date)); });
      return { branch: branch, entries: entries };
    });
    const totalItems = state.branchGroups.reduce(function (sum, group) { return sum + group.entries.length; }, 0);
    $branchMeta.textContent = state.branchGroups.length + ' 个分支 · ' + totalItems + ' 条，新内容在前';
    $branches.innerHTML = '';
    document.querySelectorAll('.branch-sentinel').forEach(function (node) { node.remove(); });
    state.branchBlocksShown = 0;
    appendBranchBlocks();
    watchBranchSentinel();
  }

  function selectItem(articleId) {
    state.selectedId = articleId;
    d3.select($canvas).selectAll('g.tree-node').classed('is-selected', function (d) { return d.item.article_id === articleId; });
    renderDetail();
  }

  function renderTopic() {
    const payload = state.payload;
    renderPicker();
    renderRange();
    renderHead(payload);
    renderTree(payload);
    renderDetail();
    renderBranches(payload);
  }

  function activate(topicId) {
    const seq = ++state.loadSeq;
    state.activeId = topicId;
    state.selectedId = '';
    syncUrl();
    renderPicker();
    loadTopic(topicId).then(function (payload) {
      if (seq !== state.loadSeq) return;
      state.payload = payload;
      renderTopic();
    }).catch(function () {
      if (seq !== state.loadSeq) return;
      $head.innerHTML = '<div class="term-placeholder">主题数据加载失败，请检查 clues/ 静态产物。</div>';
    });
  }

  function initEvents() {
    $picker.addEventListener('click', function (event) {
      const card = event.target.closest('[data-topic]');
      if (card && card.getAttribute('data-topic') !== state.activeId) {
        activate(card.getAttribute('data-topic'));
      }
    });
    $range.addEventListener('click', function (event) {
      const button = event.target.closest('[data-range]');
      if (!button || !state.payload) return;
      state.range = button.getAttribute('data-range');
      renderRange();
      renderTree(state.payload);
    });
    document.getElementById('tree-fit').addEventListener('click', function () {
      if (state.payload) renderTree(state.payload);
    });
    $branches.addEventListener('scroll', function (event) {
      const list = event.target;
      if (!list.classList || !list.classList.contains('branch-items')) return;
      if (list.scrollTop + list.clientHeight >= list.scrollHeight - BRANCH_LIST.loadThreshold) {
        appendBranchItems(list);
      }
    }, true);
    document.addEventListener('click', function (event) {
      const target = event.target.closest('[data-select]');
      if (!target || !state.payload) return;
      selectItem(target.getAttribute('data-select'));
      $treePanel.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
    AnalysisUtils.bindFullscreenToggle(document.getElementById('tree-fullscreen'), $treePanel, {
      onChange: function () {
        window.requestAnimationFrame(function () {
          if (state.payload) renderTree(state.payload);
        });
      }
    });
    window.addEventListener('resize', function () {
      window.clearTimeout(state.resizeTimer);
      state.resizeTimer = window.setTimeout(function () {
        if (state.payload) renderTree(state.payload);
      }, 180);
    });
  }

  function init() {
    const topics = topicsInManifest();
    if (!topics.length) {
      $head.innerHTML = '';
      $empty.classList.remove('hidden');
      $empty.textContent = '还没有配置技术主题（clues/topics.json）。';
      return;
    }
    initEvents();
    const requested = requestedTopic();
    const fallback = topics.find(function (topic) { return topic.status === 'ok'; }) || topics[0];
    const initial = topics.some(function (topic) { return topic.id === requested; }) ? requested : fallback.id;
    activate(initial);
  }

  document.addEventListener('DOMContentLoaded', init);
})();
