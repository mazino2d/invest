// Reads a chart out: the day under the finger, the pointer or the arrow keys.
for (const chart of document.querySelectorAll("svg.chart")) {
  const points = JSON.parse(chart.dataset.points); // [x, y, day, price, average]
  const cross = chart.querySelector(".cross");
  const dot = chart.querySelector(".dot");
  const [value, details] = chart.parentElement.querySelector(".readout").children;
  const last = points.length - 1;
  let at = last;

  const show = (index) => {
    at = Math.max(0, Math.min(last, index));
    const [x, y, day, price, average] = points[at];
    cross.setAttribute("x1", x);
    cross.setAttribute("x2", x);
    cross.setAttribute("visibility", "visible");
    dot.setAttribute("cx", x);
    dot.setAttribute("cy", y);
    value.textContent = price;
    details.textContent = `${day} · ${chart.dataset.average} ${average}`;
  };
  const reset = () => {
    show(last);
    cross.setAttribute("visibility", "hidden");
  };
  const follow = (event) => {
    const box = chart.getBoundingClientRect();
    const x = ((event.clientX - box.left) / box.width) * chart.viewBox.baseVal.width;
    let nearest = 0;
    points.forEach((point, index) => {
      if (Math.abs(point[0] - x) < Math.abs(points[nearest][0] - x)) nearest = index;
    });
    show(nearest);
  };
  chart.addEventListener("pointerdown", follow);
  chart.addEventListener("pointermove", follow);
  chart.addEventListener("pointerleave", reset);
  chart.addEventListener("blur", reset);
  chart.addEventListener("keydown", (event) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (!step) return;
    event.preventDefault();
    show(at + step);
  });
}
// A count on the overview leads to its group, which may be folded.
const unfold = () => {
  const group = location.hash && document.getElementById(location.hash.slice(1));
  if (group && "open" in group) group.open = true;
};
addEventListener("hashchange", unfold);
unfold();
