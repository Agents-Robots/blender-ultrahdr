// The comparison line, the example switches, and a note on what this screen can show.
const compare = document.getElementById("compare");
const split = document.getElementById("split");
const move = () => compare.style.setProperty("--at", split.value + "%");
split.addEventListener("input", move);
move(); // browsers restore the slider on reload

const versions = [["Ultra HDR", ""], ["Normal JPEG", "-sdr"], ["What HDR adds", "-gain"]];
for (const figure of document.querySelectorAll("[data-name]")) {
  const image = figure.querySelector("img");
  const row = document.createElement("div");
  row.className = "pick";
  row.setAttribute("role", "group");
  row.setAttribute("aria-label", "Version shown");
  versions.forEach(([label, suffix], i) => {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    button.setAttribute("aria-pressed", String(i === 0));
    button.addEventListener("click", () => {
      image.src = `img/${figure.dataset.name}${suffix}.jpg`;
      for (const other of row.children) other.setAttribute("aria-pressed", String(other === button));
    });
    row.append(button);
  });
  image.after(row);
}

const hdr = matchMedia("(dynamic-range: high)");
const report = () => {
  document.getElementById("screen").textContent = "This picture is an Ultra HDR JPEG saved with the extension. " + (hdr.matches
    ? "Your screen reports HDR, so the lanterns should glow. If they don't, your browser shows only the normal version."
    : "Your browser reports no HDR here, so you see its normal version.");
  document.getElementById("note").hidden = hdr.matches;
};
hdr.addEventListener("change", report);
report();
