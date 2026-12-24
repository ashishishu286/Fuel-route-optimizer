const plan = JSON.parse(document.getElementById("plan").textContent);
const map = L.map("map", {zoomControl:false});
const pointTrip = plan.route_geojson.type === "Point";
const coords = pointTrip ? [plan.route_geojson.coordinates] : plan.route_geojson.coordinates;
const bounds = L.latLngBounds(coords.map(([lng,lat]) => [lat,lng]));
plan.stops.forEach(stop => bounds.extend([stop.latitude,stop.longitude]));
const overview = {padding:[36,48], maxZoom:12, animate:false};
map.fitBounds(bounds, overview);
L.control.zoom({position:"topright"}).addTo(map);
const tiles = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom:19,
  attribution:'© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a> · <a href="https://www.openstreetmap.org/fixthemap">Fix the map</a> · OSRM / FOSSGIS'
}).addTo(map);
let loaded = 0;
tiles.on("tileload", () => { loaded++; document.querySelector("#offline").hidden = true; });
tiles.on("load", () => { document.querySelector("#offline").hidden = loaded > 0; });

if (!pointTrip) {
  L.geoJSON(plan.route_geojson, {color:"white", weight:8}).addTo(map);
  L.geoJSON(plan.route_geojson, {color:"#006552", weight:5}).addTo(map);
}
const buttons = [...document.querySelectorAll(".stop")];

function icon(text, style="") {
  return L.divIcon({className:"pin " + style, html:text, iconSize:[29,29]});
}
function pinStyle(stop) {
  return stop.lowest_price ? "low" : stop.estimated_price ? "estimate" : "";
}
function select(index) {
  buttons.forEach((button,i) => button.setAttribute("aria-pressed", i === index));
  markers.forEach((marker,i) => {
    marker.setIcon(icon(String(i+1), i === index ? "selected" : pinStyle(plan.stops[i])));
    marker.setZIndexOffset(i === index ? 2000 : 0);
  });
}
const markers = plan.stops.map((stop,i) => {
  const location = [stop.latitude, stop.longitude];
  const marker = L.marker(location, {icon:icon(String(i+1),pinStyle(stop)), title:stop.name});
  const content = document.createElement("div");
  const title = document.createElement("strong");
  title.textContent = stop.name;
  const detail = document.createElement("div");
  detail.textContent = stop.estimated_price ? "Estimated from the " + stop.price_source + " average" :
    stop.address + " · " + stop.miles_off_route.toFixed(1) + " mi off route";
  const reason = document.createElement("div");
  reason.textContent = stop.reason + " Next leg " + stop.miles_to_next_stop.toFixed(1) + " mi.";
  content.append(title, detail, "Mile " + stop.mile_marker.toFixed(1) + " · $" + stop.cost.toFixed(2), reason);
  marker.bindPopup(content, {autoPanPaddingTopLeft:[6,12],autoPanPaddingBottomRight:[48,10]});
  marker.on("click", () => {
    select(i);
    buttons[i].scrollIntoView({block:"nearest"});
  });
  buttons[i].addEventListener("click", () => {
    select(i);
    map.setView(location, 11, {animate:false});
    marker.openPopup();
  });
  return marker;
});
// At overview zoom, replace overlapping consecutive markers with a range.
const visible = L.layerGroup().addTo(map);
function drawStops() {
  visible.clearLayers();
  for (let first = 0; first < markers.length;) {
    const point = markers[first].getLatLng();
    const anchor = map.latLngToLayerPoint(point);
    let next = first + 1;
    while (next < markers.length && map.getZoom() < 11) {
      const pixel = map.latLngToLayerPoint(markers[next].getLatLng());
      if (anchor.distanceTo(pixel) >= 51) break;
      next++;
    }
    if (next === first + 1) {
      visible.addLayer(markers[first]);
    } else {
      const range = (first + 1) + "–" + next;
      const group = L.latLngBounds(markers.slice(first,next).map(m => m.getLatLng()));
      const badge = L.divIcon({className:"pin group",html:range,iconSize:[47,28]});
      L.marker(point,{icon:badge,title:"Zoom to stops " + range})
        .on("click", () => map.fitBounds(group,{padding:[55,55],maxZoom:11}))
        .addTo(visible);
    }
    first = next;
  }
}
map.on("zoomend",drawStops);
const origin = coords[0];
if (!pointTrip) L.circleMarker([origin[1],origin[0]], {radius:6,weight:2,color:"#102e29",fillColor:"#cdf476",fillOpacity:1})
  .addTo(map).bindTooltip(document.createTextNode(plan.start));
const end = coords.at(-1);
L.marker([end[1],end[0]], {icon:icon("⚑","finish"), title:pointTrip ? "Start and finish" : "Finish"}).addTo(map)
  .bindTooltip(document.createTextNode(plan.finish));
function fit() {
  map.closePopup();
  select(-1);
  map.fitBounds(bounds, overview);
}
document.getElementById("fit").addEventListener("click", fit);
drawStops();
