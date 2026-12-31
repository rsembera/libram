/* Stats: five small charts, drawn as SVG at the size of their box and drawn
   again when that changes. */
const CHARTS = {
    books:      { url: '/api/books-per-month',        render: renderBooksChart },
    pagesmonth: { url: '/api/pages-per-month',        render: renderPagesPerMonthChart },
    pages:      { url: '/api/pages-per-day-by-month', render: renderPagesChart },
    types:      { url: '/api/books-by-type',          render: renderTypesChart },
    ratings:    { url: '/api/books-by-rating',        render: renderRatingsChart },
};

document.querySelectorAll('[data-chart]').forEach(async function(box) {
    const chart = CHARTS[box.dataset.chart];
    try {
        const response = await fetch(chart.url);
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const data = await response.json();
        const draw = function() { chart.render(box, data); };
        let width = 0;
        new ResizeObserver(function() {
            if (box.clientWidth === width) return;
            width = box.clientWidth;
            draw();
        }).observe(box);
        // Day and night have their own colours
        window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', draw);
    } catch (error) {
        console.error('Failed to load chart data:', error);
        box.innerHTML = '<p class="chart-error">This chart could not be loaded.</p>';
    }
});

// Text from the database (type names) goes into SVG markup built as a string
function escapeXml(value) {
    return String(value).replace(/[&<>"']/g, ch => (
        { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]
    ));
}

function chartColors() {
    const styles = getComputedStyle(document.documentElement);
    const get = (name, fallback) => styles.getPropertyValue(name).trim() || fallback;
    return {
        get,
        empty: get('--chart-empty', '#E5E7EB'),
        text: get('--text-secondary', '#4B5563'),
        textPrimary: get('--text-primary', '#1F2937'),
        grid: get('--chart-grid', '#c8c4d8'),
    };
}

/**
 * Vertical bar chart with one bar per month (the three by-month charts).
 *
 * options:
 *   valueKey    - field of each data row to plot ('count', 'pages', 'avg')
 *   barColor    - fill for non-zero bars
 *   leftPadding - room for y-axis labels (wider for large numbers)
 *   formatValue - formats y-axis labels (default: plain number)
 *   tooltip     - (row) => text after "Mon YYYY: " in the hover tooltip
 */
function renderMonthlyBarChart(container, data, options) {
    const colors = chartColors();
    const formatValue = options.formatValue || (v => v);
    
    // Chart dimensions
    const width = container.clientWidth || 280;
    const height = container.clientHeight || 100;
    const padding = { top: 8, right: 8, bottom: 22, left: options.leftPadding || 28 };
    
    const chartWidth = width - padding.left - padding.right;
    const chartHeight = height - padding.top - padding.bottom;
    
    // Find max value for scaling (10% headroom)
    const maxValue = Math.max(...data.map(d => d[options.valueKey]), 1);
    const yMax = Math.ceil(maxValue * 1.1);
    
    // Calculate bar dimensions
    const barCount = data.length;
    const barGap = 4;
    const barWidth = (chartWidth - (barCount - 1) * barGap) / barCount;
    
    // Create SVG
    let svg = `<svg width="${width}" height="${height}" class="books-chart-svg">`;
    
    // Y-axis gridlines and labels
    const gridLines = 4;
    for (let i = 0; i <= gridLines; i++) {
        const y = padding.top + chartHeight - (i / gridLines) * chartHeight;
        const value = Math.round((i / gridLines) * yMax);
        
        // Gridline
        svg += `<line x1="${padding.left}" y1="${y}" x2="${width - padding.right}" y2="${y}" 
                      stroke="${colors.grid}" stroke-width="1" />`;
        
        // Y-axis label (only show a few)
        if (i === 0 || i === gridLines || i === gridLines / 2) {
            svg += `<text x="${padding.left - 6}" y="${y + 3}" 
                          text-anchor="end" font-size="11" fill="${colors.text}">${formatValue(value)}</text>`;
        }
    }
    
    // Bars
    data.forEach((d, i) => {
        const value = d[options.valueKey];
        const x = padding.left + i * (barWidth + barGap);
        const barHeight = (value / yMax) * chartHeight;
        const y = padding.top + chartHeight - barHeight;
        
        // Bar
        const color = value > 0 ? options.barColor : colors.empty;
        svg += `<rect x="${x}" y="${y}" width="${barWidth}" height="${barHeight}" 
                      fill="${color}" rx="2" class="chart-bar">
                  <title>${d.label} ${d.year}: ${options.tooltip(d)}</title>
                </rect>`;
        
        // X-axis label (show every other month to avoid crowding)
        if (i % 2 === 0 || barCount <= 6) {
            svg += `<text x="${x + barWidth / 2}" y="${height - 4}" 
                          text-anchor="middle" font-size="11" fill="${colors.text}">${d.label}</text>`;
        }
    });
    
    svg += '</svg>';
    container.innerHTML = svg;
}

function renderBooksChart(container, data) {
    renderMonthlyBarChart(container, data, {
        valueKey: 'count',
        barColor: chartColors().get('--chart-bar', '#667eea'),
        tooltip: d => `${d.count} book${d.count !== 1 ? 's' : ''}`,
    });
}

function renderPagesPerMonthChart(container, data) {
    // Wider left padding for the larger numbers.
    renderMonthlyBarChart(container, data, {
        valueKey: 'pages',
        barColor: chartColors().get('--chart-bar', '#667eea'),
        leftPadding: 44,
        formatValue: v => v.toLocaleString(),
        tooltip: d => `${d.pages.toLocaleString()} pages`,
    });
}

function renderPagesChart(container, data) {
    renderMonthlyBarChart(container, data, {
        valueKey: 'avg',
        barColor: chartColors().get('--chart-bar-alt', '#10B981'),
        tooltip: d => `${d.avg} pg/day avg`,
    });
}

/**
 * Horizontal bar chart: a name on the left, a bar, and the count after it
 * (by type and by rating). colorFor(row) returns each bar's fill.
 */
function renderHorizontalBarChart(container, data, colorFor) {
    const colors = chartColors();
    
    // Chart dimensions
    const width = container.clientWidth || 280;
    const height = container.clientHeight || 100;
    const padding = { top: 4, right: 8, bottom: 4, left: 8 };
    
    const chartWidth = width - padding.left - padding.right;
    const chartHeight = height - padding.top - padding.bottom;
    
    // Find max count for scaling
    const maxCount = Math.max(...data.map(d => d.count), 1);
    
    // Calculate bar dimensions
    const barCount = data.length;
    const barGap = 6;
    const barHeight = Math.min(24, (chartHeight - (barCount - 1) * barGap) / barCount);
    const labelWidth = 84; // Space for name on left
    const countWidth = 32; // Space for count on right
    const barMaxWidth = chartWidth - labelWidth - countWidth - 8;
    
    // Create SVG
    let svg = `<svg width="${width}" height="${height}" class="types-chart-svg">`;
    
    // Bars with labels
    data.forEach((d, i) => {
        const y = padding.top + i * (barHeight + barGap);
        const barWidth = (d.count / maxCount) * barMaxWidth;
        const name = escapeXml(d.name);
        
        // Name (left)
        svg += `<text x="${padding.left}" y="${y + barHeight / 2 + 4}" 
                      font-size="13" font-weight="500" fill="${colors.textPrimary}">${name}</text>`;
        
        // Bar
        if (barWidth > 0) {
            svg += `<rect x="${padding.left + labelWidth}" y="${y}" 
                          width="${barWidth}" height="${barHeight}" 
                          fill="${escapeXml(colorFor(d))}" rx="3" class="chart-bar">
                      <title>${name}: ${d.count} book${d.count !== 1 ? 's' : ''}</title>
                    </rect>`;
        }
        
        // Count (right of bar)
        svg += `<text x="${padding.left + labelWidth + barWidth + 6}" y="${y + barHeight / 2 + 4}" 
                      font-size="12" fill="${colors.text}">${d.count}</text>`;
    });
    
    svg += '</svg>';
    container.innerHTML = svg;
}

function renderTypesChart(container, data) {
    // Each bar uses the type's own color
    renderHorizontalBarChart(container, data, d => d.color);
}

function renderRatingsChart(container, data) {
    // Rating tier colors match the rating star CSS classes, including any
    // custom colors set for the 5 and 1 tiers via CSS variables.
    // Rows arrive ordered 5 down to 1 from the API.
    const colors = chartColors();
    const ratingColors = {
        5: colors.get('--rating-5-star', '#10B981'),
        4: '#D9921F',
        3: '#8A9593',
        2: '#9A6327',
        1: colors.get('--rating-1-star', '#1F2937'),
    };
    renderHorizontalBarChart(container, data, d => ratingColors[d.rating] || colors.text);
}
