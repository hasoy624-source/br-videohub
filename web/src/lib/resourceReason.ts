export function resourceReason(text:string){
  if(text.startsWith("检测到游戏：")) return "高负载应用正在运行";
  return text.replace("游戏已关闭，冷却中","资源恢复等待中").replace("全屏游戏","全屏应用");
}
