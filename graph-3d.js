(function (global) {
  const LIBRARY_SRC = 'vendor/3d-force-graph.min.js?v=1.73.3';
  let libraryPromise = null;

  function loadLibrary() {
    if (typeof global.ForceGraph3D === 'function') {
      return Promise.resolve();
    }
    if (!libraryPromise) {
      libraryPromise = new Promise(function (resolve, reject) {
        const script = document.createElement('script');
        script.src = LIBRARY_SRC;
        script.async = true;
        script.onload = function () {
          if (typeof global.ForceGraph3D === 'function') {
            resolve();
          } else {
            reject(new Error('ForceGraph3D is missing after loading ' + LIBRARY_SRC));
          }
        };
        script.onerror = function () {
          reject(new Error('Failed to load ' + LIBRARY_SRC));
        };
        document.head.appendChild(script);
      }).catch(function (error) {
        libraryPromise = null;
        throw error;
      });
    }
    return libraryPromise;
  }

  function supportsWebGL() {
    try {
      const canvas = document.createElement('canvas');
      return !!(global.WebGLRenderingContext && (canvas.getContext('webgl') || canvas.getContext('experimental-webgl')));
    } catch (error) {
      return false;
    }
  }

  // zoomToFit frames the farthest node from the origin, so a loose node drifting away shrinks the whole view.
  function gravityForce(strength, depthStrength) {
    let nodes = [];
    function force(alpha) {
      nodes.forEach(function (node) {
        node.vx -= node.x * strength * alpha;
        node.vy -= node.y * strength * alpha;
        node.vz -= (node.z || 0) * depthStrength * alpha;
      });
    }
    force.initialize = function (list) {
      nodes = list;
    };
    return force;
  }

  function fadeColor(hex, amount) {
    const match = /^#?([0-9a-f]{6})$/i.exec(String(hex || ''));
    if (!match) {
      return hex;
    }
    const value = parseInt(match[1], 16);
    const channels = [(value >> 16) & 255, (value >> 8) & 255, value & 255].map(function (channel) {
      return Math.round(channel + (255 - channel) * amount);
    });
    return 'rgb(' + channels.join(',') + ')';
  }

  function Graph3DView(container, options) {
    this.container = container;
    this.options = Object.assign({
      height: 480,
      showNodeLabels: true,
      showEdgeLabels: true,
      arrows: false,
      nodeRelSize: 5,
      charge: -60,
      linkDistance: 40,
      gravity: 0.08,
      depthGravity: 0.2,
      caption: '左键拖动旋转 · 滚轮缩放 · 右键平移 · 可拖动节点',
      nodeText: function (node) { return node.label || ''; },
      nodeTitle: function (node) { return node.label || ''; },
      linkText: function (link) { return link.label || ''; },
      linkTitle: function (link) { return link.label || ''; },
      onNodeClick: null
    }, options || {});
    this.graph = null;
    this.activeId = '';
    this.fitted = false;
    this.fitTimer = 0;
    this.nodeLabelEls = new Map();
    this.edgeLabelEls = new Map();
    this.labelRaf = 0;
    this.boundTick = this.tick.bind(this);
    this.setup();
  }

  Graph3DView.prototype.setup = function () {
    this.container.innerHTML = '';
    this.container.classList.add('graph-3d-root');
    this.container.style.height = this.options.height + 'px';
    this.stage = document.createElement('div');
    this.stage.className = 'graph-3d-stage';
    this.labelLayer = document.createElement('div');
    this.labelLayer.className = 'graph-3d-labels';
    this.caption = document.createElement('div');
    this.caption.className = 'graph-3d-caption';
    this.caption.textContent = this.options.caption;
    this.container.appendChild(this.stage);
    this.container.appendChild(this.labelLayer);
    this.container.appendChild(this.caption);
  };

  Graph3DView.prototype.ensureGraph = function () {
    if (this.graph) {
      return this.graph;
    }
    const self = this;
    this.graph = global.ForceGraph3D({ controlType: 'orbit', rendererConfig: { antialias: true, alpha: true } })(this.stage)
      .backgroundColor('#f8fafc')
      .showNavInfo(false)
      .nodeId('id')
      .nodeVal(function (node) { return node.val || 1; })
      .nodeRelSize(this.options.nodeRelSize)
      .nodeOpacity(0.92)
      .nodeColor(function (node) {
        return self.activeId && node.id !== self.activeId ? fadeColor(node.color, 0.55) : node.color;
      })
      .nodeLabel(function (node) { return self.options.nodeTitle(node); })
      .linkLabel(function (link) { return self.options.linkTitle(link); })
      .linkColor(function () { return '#64748b'; })
      .linkOpacity(0.6)
      .linkWidth(function (link) { return link.width || 0.6; })
      .linkDirectionalArrowLength(this.options.arrows ? 3.2 : 0)
      .linkDirectionalArrowRelPos(0.94)
      .warmupTicks(60)
      .cooldownTicks(80)
      .onNodeHover(function (node) {
        self.stage.style.cursor = node ? 'pointer' : '';
        self.caption.textContent = node ? self.options.nodeTitle(node) : self.options.caption;
      })
      .onNodeClick(function (node) {
        if (typeof self.options.onNodeClick === 'function') {
          self.options.onNodeClick(node);
        }
      })
      .onEngineStop(function () {
        if (!self.fitted) {
          self.fitted = true;
          self.graph.zoomToFit(400, 40);
        }
      });
    this.graph.d3Force('charge').strength(this.options.charge);
    this.graph.d3Force('link').distance(this.options.linkDistance);
    this.graph.d3Force('gravity', gravityForce(this.options.gravity, this.options.depthGravity));
    this.graph.width(Math.max(280, this.container.clientWidth || 640)).height(this.options.height);
    this.tick();
    return this.graph;
  };

  Graph3DView.prototype.render = function (data) {
    const self = this;
    this.ensureGraph();
    this.fitted = false;
    this.graph.graphData({
      nodes: (data.nodes || []).map(function (node) { return Object.assign({}, node); }),
      links: (data.links || []).map(function (link) { return Object.assign({}, link); })
    });
    this.rebuildNodeLabels();
    this.rebuildEdgeLabels();
    // The engine only stops after its cooldown, which can take seconds on slow GPUs; frame the warmed-up layout right away.
    global.clearTimeout(this.fitTimer);
    this.fitTimer = global.setTimeout(function () {
      if (self.graph) {
        self.graph.zoomToFit(0, 40);
      }
    }, 300);
  };

  Graph3DView.prototype.rebuildNodeLabels = function () {
    this.nodeLabelEls.forEach(function (el) { el.remove(); });
    this.nodeLabelEls = new Map();
    const self = this;
    (this.graph.graphData().nodes || []).forEach(function (node) {
      const text = self.options.nodeText(node, self.options.showNodeLabels);
      if (!text) {
        return;
      }
      const el = document.createElement('span');
      el.className = 'graph-3d-node-label';
      el.textContent = text;
      el.style.borderColor = node.color || '#a5b4fc';
      self.labelLayer.appendChild(el);
      self.nodeLabelEls.set(node.id, el);
    });
  };

  Graph3DView.prototype.rebuildEdgeLabels = function () {
    this.edgeLabelEls.forEach(function (el) { el.remove(); });
    this.edgeLabelEls = new Map();
    if (!this.options.showEdgeLabels) {
      return;
    }
    const self = this;
    (this.graph.graphData().links || []).forEach(function (link, index) {
      const text = self.options.linkText(link);
      if (!text) {
        return;
      }
      const el = document.createElement('span');
      el.className = 'graph-3d-edge-label';
      el.textContent = text;
      self.labelLayer.appendChild(el);
      self.edgeLabelEls.set(index, el);
    });
  };

  Graph3DView.prototype.place = function (el, x, y, z, centered) {
    const pos = this.graph.graph2ScreenCoords(x, y, z);
    const width = this.graph.width();
    const height = this.graph.height();
    if (!pos || pos.x < -60 || pos.y < -24 || pos.x > width + 60 || pos.y > height + 24) {
      el.style.display = 'none';
      return;
    }
    el.style.display = 'block';
    el.style.transform = centered
      ? 'translate(' + Math.round(pos.x) + 'px,' + Math.round(pos.y) + 'px) translate(-50%,-50%)'
      : 'translate(' + Math.round(pos.x + 8) + 'px,' + Math.round(pos.y - 8) + 'px)';
  };

  Graph3DView.prototype.tick = function () {
    if (!this.graph) {
      this.labelRaf = 0;
      return;
    }
    const data = this.graph.graphData();
    const self = this;
    (data.nodes || []).forEach(function (node) {
      const el = self.nodeLabelEls.get(node.id);
      if (el && node.x != null) {
        self.place(el, node.x, node.y, node.z, false);
      }
    });
    (data.links || []).forEach(function (link, index) {
      const el = self.edgeLabelEls.get(index);
      const source = link.source;
      const target = link.target;
      if (!el || typeof source !== 'object' || typeof target !== 'object' || source.x == null || target.x == null) {
        return;
      }
      self.place(el, (source.x + target.x) / 2, (source.y + target.y) / 2, (source.z + target.z) / 2, true);
    });
    this.labelRaf = global.requestAnimationFrame(this.boundTick);
  };

  Graph3DView.prototype.setNodeLabelsVisible = function (visible) {
    this.options.showNodeLabels = !!visible;
    if (this.graph) {
      this.rebuildNodeLabels();
    }
  };

  Graph3DView.prototype.setEdgeLabelsVisible = function (visible) {
    this.options.showEdgeLabels = !!visible;
    if (this.graph) {
      this.rebuildEdgeLabels();
    }
  };

  Graph3DView.prototype.setActive = function (nodeId) {
    this.activeId = nodeId || '';
    if (this.graph) {
      this.graph.nodeColor(this.graph.nodeColor());
    }
  };

  Graph3DView.prototype.resize = function (height) {
    if (height) {
      this.options.height = height;
      this.container.style.height = height + 'px';
    }
    if (this.graph) {
      this.graph.width(Math.max(280, this.container.clientWidth || 640)).height(this.options.height);
    }
  };

  Graph3DView.prototype.isAttached = function () {
    return this.container.isConnected;
  };

  Graph3DView.prototype.destroy = function () {
    global.clearTimeout(this.fitTimer);
    if (this.labelRaf) {
      global.cancelAnimationFrame(this.labelRaf);
      this.labelRaf = 0;
    }
    if (this.graph) {
      this.graph.pauseAnimation();
      const renderer = typeof this.graph.renderer === 'function' ? this.graph.renderer() : null;
      if (typeof this.graph._destructor === 'function') {
        this.graph._destructor();
      }
      if (renderer && typeof renderer.forceContextLoss === 'function') {
        renderer.forceContextLoss();
      }
      this.graph = null;
    }
    this.nodeLabelEls = new Map();
    this.edgeLabelEls = new Map();
    this.container.innerHTML = '';
    this.container.classList.remove('graph-3d-root');
  };

  global.Graph3DView = {
    load: loadLibrary,
    isSupported: supportsWebGL,
    create: function (container, options) {
      return new Graph3DView(container, options);
    }
  };
})(window);
