// All coordinates are in a 540 by 960 design space. No script comes from the brief.
function drawScene(canvas, scene, seconds) {
  const g = canvas.getContext("2d");
  g.setTransform(canvas.width / 540, 0, 0, canvas.height / 960, 0, 0);
  g.fillStyle = scene.background;
  g.fillRect(0, 0, 540, 960);
  for (const layer of scene.layers) {
    const t = seconds - (layer.start || 0);
    if (t < 0) continue;
    const p = 1 - Math.pow(1 - Math.min(1,t / (layer.enter || 0.6)),3);
    g.save();
    g.translate(layer.x + (layer.dx || 0)*p, layer.y + (layer.dy || 0)*p);
    g.rotate((layer.angle || 0)*p*Math.PI/180);
    g.globalAlpha = p;
    g.fillStyle = g.strokeStyle = layer.color;
    const width = layer.w || 1, height = layer.h || 1;
    switch (layer.kind) {
      case "text":
        g.font = "600 "+(layer.size || 32)+"px '"+(scene.font || "Nirmala UI")+"'";
        g.fillText(layer.text, 0, 0, width === 1 ? 460 : width);
        break;
      case "circle": case "ring":
        g.beginPath(); g.arc(0,0,Math.abs(width)*p,0,2*Math.PI);
        if (layer.kind === "ring") {g.lineWidth=height; g.stroke();} else g.fill();
        break;
      case "rect": g.fillRect(0,0,width*p,height); break;
      case "line":
        g.lineWidth=layer.size||3; g.beginPath(); g.moveTo(0,0);
        g.lineTo(width*p,height*p); g.stroke(); break;
    }
    g.restore();
  }
}
