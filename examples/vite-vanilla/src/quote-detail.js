const svgNS = "http://www.w3.org/2000/svg";

function formatPrice(value) {
  return new Intl.NumberFormat(undefined, {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 2,
  }).format(Number(value));
}

function stat(label, value) {
  const item = document.createElement("div");
  const name = document.createElement("span");
  const result = document.createElement("strong");
  name.textContent = label;
  result.textContent = value;
  item.append(name, result);
  return item;
}

function quoteView(el, onSelect) {
  const root = document.createElement("section");
  root.className = "quote-detail";
  const header = document.createElement("header");
  const heading = document.createElement("div");
  heading.innerHTML = "<span>Quote detail</span><strong>Closing price and range</strong>";
  const select = document.createElement("select");
  select.setAttribute("aria-label", "Ticker");
  header.append(heading, select);

  const stats = document.createElement("div");
  stats.className = "quote-stats";
  const svg = document.createElementNS(svgNS, "svg");
  svg.setAttribute("viewBox", "0 0 640 180");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "Closing price history");
  root.append(header, stats, svg);
  el.append(root);

  function draw(rows, symbol) {
    const symbols = [...new Set(rows.map((row) => row.Symbol))];
    if (!symbols.includes(symbol)) {
      symbol = symbols[0] || "";
    }
    select.replaceChildren(
      ...symbols.map((name) => {
        const option = document.createElement("option");
        option.value = name;
        option.textContent = name;
        option.selected = name === symbol;
        return option;
      }),
    );

    const series = rows
      .filter((row) => row.Symbol === symbol)
      .sort((left, right) => new Date(left.Date) - new Date(right.Date));
    const latest = series.at(-1);
    if (!latest) {
      return;
    }
    const first = series[0];
    const periodMove = Number(latest.Close) / Number(first.Close) - 1;
    stats.replaceChildren(
      stat("Close", formatPrice(latest.Close)),
      stat("Period", `${periodMove >= 0 ? "+" : ""}${(periodMove * 100).toFixed(1)}%`),
      stat("Day range", `${formatPrice(latest.Low)} to ${formatPrice(latest.High)}`),
    );

    const values = series.map((row) => Number(row.Close));
    const low = Math.min(...values);
    const high = Math.max(...values);
    const span = Math.max(high - low, 1);
    const x = (index) => 24 + (index / Math.max(series.length - 1, 1)) * 592;
    const y = (value) => 154 - ((value - low) / span) * 128;
    const path = document.createElementNS(svgNS, "path");
    path.setAttribute(
      "d",
      values.map((value, index) => `${index ? "L" : "M"}${x(index)} ${y(value)}`).join(" "),
    );
    path.setAttribute("class", "quote-line");
    const guide = document.createElementNS(svgNS, "line");
    guide.setAttribute("x1", "24");
    guide.setAttribute("x2", "616");
    guide.setAttribute("y1", "154");
    guide.setAttribute("y2", "154");
    guide.setAttribute("class", "quote-guide");
    svg.replaceChildren(guide, path);
  }

  select.addEventListener("change", () => onSelect(select.value));
  return draw;
}

export function showQuotes(el, rows) {
  const draw = quoteView(el, (symbol) => draw(rows, symbol));
  draw(rows, rows[0]?.Symbol);
}

function render({ model, el }) {
  const draw = quoteView(el, (symbol) => {
    model.set("symbol", symbol);
    model.save_changes();
  });
  const update = () => draw(model.get("rows"), model.get("symbol"));
  model.on("change:rows", update);
  model.on("change:symbol", update);
  update();
  return () => {
    model.off("change:rows", update);
    model.off("change:symbol", update);
    el.replaceChildren();
  };
}

export default { render };
