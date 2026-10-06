import { useLayoutEffect, useRef } from 'react'

import wordmarkUrl from './assets/leviathanvestry-display.svg'

const HERO_ASPECT = 1104 / 594
const WORDMARK_WIDTH = 716
const WORDMARK_ASPECT = WORDMARK_WIDTH / 109
const WORDMARK_WIDTH_RATIO = 0.783
const MAX_DPR = 2

const motion = {
  nScale: 0.22,
  nOctaves: 1,
  nPersist: 0.1,
  nSpeed: 0.11,
  nWarp: 0.7,
  cycles: 2,
  brightness: 1,
  contrast: 1,
  crush: 5.95,
  mix: 0.55,
  grainScale: 1,
  grainGain: 0.11,
  logoSway: 0.01,
  logoFlipLo: 0.3,
  logoFlipHi: 0.75,
  fadeInMs: 1800,
}

const vertex = `
attribute vec2 a_pos;
void main(){gl_Position=vec4(a_pos,0.,1.);}
`

const fragment = `
precision highp float;
uniform vec2 u_res;
uniform float u_time;
uniform float u_scale;
uniform int u_oct;
uniform float u_persist;
uniform float u_warp;
uniform float u_cycles;
uniform float u_bright;
uniform float u_ncontrast;
uniform float u_crush;
uniform float u_mix;
uniform float u_grainScale;
uniform float u_grainGain;
uniform float u_grainTime;
uniform vec3 u_colBase;
uniform vec3 u_colCream;
uniform float u_logoSway;
uniform float u_logoFlipLo;
uniform float u_logoFlipHi;
uniform float u_fade;
uniform sampler2D u_tex;
uniform float u_texReady;

vec3 mod289(vec3 x){return x-floor(x*(1./289.))*289.;}
vec4 mod289(vec4 x){return x-floor(x*(1./289.))*289.;}
vec4 permute(vec4 x){return mod289(((x*34.)+1.)*x);}
vec4 taylorInvSqrt(vec4 r){return 1.79284291400159-.85373472095314*r;}
float snoise(vec3 v){
  const vec2 C=vec2(1./6.,1./3.);const vec4 D=vec4(0.,.5,1.,2.);
  vec3 i=floor(v+dot(v,C.yyy));vec3 x0=v-i+dot(i,C.xxx);
  vec3 g=step(x0.yzx,x0.xyz);vec3 l=1.-g;
  vec3 i1=min(g.xyz,l.zxy);vec3 i2=max(g.xyz,l.zxy);
  vec3 x1=x0-i1+C.xxx;vec3 x2=x0-i2+C.yyy;vec3 x3=x0-D.yyy;
  i=mod289(i);
  vec4 p=permute(permute(permute(i.z+vec4(0.,i1.z,i2.z,1.))+i.y+vec4(0.,i1.y,i2.y,1.))+i.x+vec4(0.,i1.x,i2.x,1.));
  float n_=.142857142857;vec3 ns=n_*D.wyz-D.xzx;
  vec4 j=p-49.*floor(p*ns.z*ns.z);vec4 x_=floor(j*ns.z);vec4 y_=floor(j-7.*x_);
  vec4 x=x_*ns.x+ns.yyyy;vec4 y=y_*ns.x+ns.yyyy;vec4 h=1.-abs(x)-abs(y);
  vec4 b0=vec4(x.xy,y.xy);vec4 b1=vec4(x.zw,y.zw);
  vec4 s0=floor(b0)*2.+1.;vec4 s1=floor(b1)*2.+1.;vec4 sh=-step(h,vec4(0.));
  vec4 a0=b0.xzyw+s0.xzyw*sh.xxyy;vec4 a1=b1.xzyw+s1.xzyw*sh.zzww;
  vec3 p0=vec3(a0.xy,h.x);vec3 p1=vec3(a0.zw,h.y);vec3 p2=vec3(a1.xy,h.z);vec3 p3=vec3(a1.zw,h.w);
  vec4 norm=taylorInvSqrt(vec4(dot(p0,p0),dot(p1,p1),dot(p2,p2),dot(p3,p3)));
  p0*=norm.x;p1*=norm.y;p2*=norm.z;p3*=norm.w;
  vec4 m=max(.6-vec4(dot(x0,x0),dot(x1,x1),dot(x2,x2),dot(x3,x3)),0.);m=m*m;
  return 42.*dot(m*m,vec4(dot(p0,x0),dot(p1,x1),dot(p2,x2),dot(p3,x3)));
}
vec2 rotate2(vec2 v){float c=.8660254,s=.5;return vec2(v.x*c-v.y*s,v.x*s+v.y*c);}
float fbm(vec3 p){
  float v=0.,a=1.,f=1.,m=0.;
  for(int i=0;i<6;i++){
    if(i>=u_oct)break;
    vec2 rxy=rotate2(p.xy*f);
    v+=snoise(vec3(rxy+vec2(17.3,4.1),p.z*f))*a;
    m+=a;a*=u_persist;f*=2.;
  }
  return v/m;
}
float hash(vec2 p){
  vec3 p3=fract(vec3(p.xyx)*.1031);
  p3+=dot(p3,p3.yzx+33.33);
  return fract((p3.x+p3.y)*p3.z);
}
float tri(float x){return fract(x)-.5;}
float dither(vec2 fc){return(tri(fc.x*.5)+tri(fc.y*.5))*(1./255.);}
float grain1(vec2 fc){
  vec2 gc=floor(fc/max(u_grainScale,1.));
  return hash(gc+vec2(u_grainTime*7.3,u_grainTime*3.7));
}
vec2 texUv(vec2 uv){return vec2(uv.x,1.-uv.y);}

void main(){
  float aspect=u_res.x/u_res.y;
  vec2 uv=gl_FragCoord.xy/u_res;
  vec2 st=uv*vec2(aspect,1.)*u_scale+vec2(5.3,2.7);
  float wx=fbm(vec3(st,u_time));
  float wy=fbm(vec3(st+vec2(3.7,1.9),u_time+1.3));
  vec2 warp=vec2(wx,wy)*u_warp;
  float n=fbm(vec3(st+warp,u_time+.7));
  n=n*.5+.5;

  float cycled=abs(sin(n*u_cycles*3.14159));
  cycled=(cycled-.5)*u_ncontrast+.5;
  cycled=clamp(cycled,0.,1.);
  cycled=pow(cycled,u_crush)*u_bright;
  cycled=clamp(cycled,0.,1.);

  vec3 col=mix(u_colBase,u_colCream,cycled*u_mix*u_fade);
  if(u_texReady>.5){
    vec2 sway=warp*u_logoSway*u_fade*vec2(1./aspect,1.);
    vec4 logo=texture2D(u_tex,texUv(uv+sway));
    float flip=smoothstep(u_logoFlipLo,u_logoFlipHi,cycled)*u_fade;
    vec3 logoCol=mix(vec3(1.),u_colBase,flip);
    col=mix(col,logoCol,logo.a);
  }

  col+=vec3(dither(gl_FragCoord.xy));
  if(u_grainGain>0.){
    float g=grain1(gl_FragCoord.xy)*2.-1.;
    col=clamp(col+g*u_grainGain*.5,0.,1.);
  }
  gl_FragColor=vec4(col,1.);
}
`

function compileShader(gl, type, source) {
  const shader = gl.createShader(type)
  gl.shaderSource(shader, source)
  gl.compileShader(shader)
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
    const message = gl.getShaderInfoLog(shader)
    gl.deleteShader(shader)
    throw new Error(message || 'Unable to compile the WebGL hero shader')
  }
  return shader
}

function createTexture(gl) {
  const texture = gl.createTexture()
  gl.bindTexture(gl.TEXTURE_2D, texture)
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR)
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR)
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE)
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE)
  return texture
}

export function WebGLHero({
  className = '',
  label = 'Leviathanvestry',
  fill = false,
  blue = false,
  wordmarkOffset = 0,
}) {
  const rootRef = useRef(null)
  const canvasRef = useRef(null)
  const fallbackRef = useRef(null)

  useLayoutEffect(() => {
    const root = rootRef.current
    const canvas = canvasRef.current
    if (!root || !canvas) return undefined

    const gl =
      canvas.getContext('webgl', { antialias: false, alpha: false }) ??
      canvas.getContext('experimental-webgl', { antialias: false, alpha: false })
    if (!gl) return undefined

    const vertexShader = compileShader(gl, gl.VERTEX_SHADER, vertex)
    const fragmentShader = compileShader(gl, gl.FRAGMENT_SHADER, fragment)
    const program = gl.createProgram()
    gl.attachShader(program, vertexShader)
    gl.attachShader(program, fragmentShader)
    gl.linkProgram(program)
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
      throw new Error(gl.getProgramInfoLog(program) || 'Unable to link the WebGL hero program')
    }
    // biome-ignore lint/correctness/useHookAtTopLevel: WebGL useProgram binds a shader program, not a React hook.
    gl.useProgram(program)

    const buffer = gl.createBuffer()
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer)
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW)
    const position = gl.getAttribLocation(program, 'a_pos')
    gl.enableVertexAttribArray(position)
    gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0)

    const uniform = (name) => gl.getUniformLocation(program, name)
    gl.uniform1f(uniform('u_scale'), motion.nScale)
    gl.uniform1i(uniform('u_oct'), motion.nOctaves)
    gl.uniform1f(uniform('u_persist'), motion.nPersist)
    gl.uniform1f(uniform('u_warp'), motion.nWarp)
    gl.uniform1f(uniform('u_cycles'), motion.cycles)
    gl.uniform1f(uniform('u_bright'), motion.brightness)
    gl.uniform1f(uniform('u_ncontrast'), motion.contrast)
    gl.uniform1f(uniform('u_crush'), motion.crush)
    gl.uniform1f(uniform('u_mix'), motion.mix)
    gl.uniform1f(uniform('u_grainGain'), motion.grainGain)
    gl.uniform3f(uniform('u_colBase'), ...(blue ? [0.045, 0.053, 0.069] : [0.051, 0.051, 0.051]))
    gl.uniform3f(uniform('u_colCream'), ...(blue ? [0.802, 0.835, 0.876] : [0.894, 0.863, 0.835]))
    gl.uniform1f(uniform('u_logoSway'), motion.logoSway)
    gl.uniform1f(uniform('u_logoFlipLo'), motion.logoFlipLo)
    gl.uniform1f(uniform('u_logoFlipHi'), motion.logoFlipHi)
    gl.uniform1f(uniform('u_texReady'), 0)
    gl.uniform1f(uniform('u_fade'), 0)
    gl.uniform1i(uniform('u_tex'), 0)

    const resolution = uniform('u_res')
    const time = uniform('u_time')
    const grainTime = uniform('u_grainTime')
    const grainScale = uniform('u_grainScale')
    const fade = uniform('u_fade')
    const textureReady = uniform('u_texReady')
    const texture = createTexture(gl)
    const textureCanvas = document.createElement('canvas')
    const textureContext = textureCanvas.getContext('2d')
    const wordmark = new Image()
    let dpr = 1
    let loaded = false
    let uploaded = false
    let visible = false
    let running = false
    let raf = 0
    let start = -1
    let grainFrame = 0
    const seed = Math.random() * 1000
    const timeSpeed = motion.nSpeed * 0.003 * 60
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches

    const uploadWordmark = () => {
      if (!loaded || !textureContext || canvas.width === 0 || canvas.height === 0) return
      textureCanvas.width = canvas.width
      textureCanvas.height = canvas.height
      textureContext.clearRect(0, 0, textureCanvas.width, textureCanvas.height)
      const cssWidth = canvas.width / dpr
      const drawWidth = Math.min(WORDMARK_WIDTH, cssWidth * WORDMARK_WIDTH_RATIO) * dpr
      const drawHeight = drawWidth / WORDMARK_ASPECT
      const x = (textureCanvas.width - drawWidth) / 2
      const y = ((fill ? textureCanvas.width / HERO_ASPECT : textureCanvas.height) - drawHeight) / 2 + wordmarkOffset * dpr
      textureContext.drawImage(wordmark, x, y, drawWidth, drawHeight)
      gl.activeTexture(gl.TEXTURE0)
      gl.bindTexture(gl.TEXTURE_2D, texture)
      gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true)
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, textureCanvas)
      gl.uniform1f(textureReady, 1)
      uploaded = true
    }

    const resize = () => {
      dpr = Math.min(window.devicePixelRatio || 1, MAX_DPR)
      const width = Math.max(1, Math.round(root.clientWidth * dpr))
      const height = Math.max(1, Math.round(root.clientHeight * dpr))
      if (canvas.width !== width || canvas.height !== height) {
        canvas.width = width
        canvas.height = height
        uploadWordmark()
      }
      gl.viewport(0, 0, width, height)
      gl.uniform2f(resolution, width, height)
      gl.uniform1f(grainScale, motion.grainScale * dpr)
    }

    const render = (elapsed, fadeAmount) => {
      gl.uniform1f(time, seed + (elapsed / 1000) * timeSpeed)
      gl.uniform1f(grainTime, grainFrame % 100)
      gl.uniform1f(fade, fadeAmount)
      grainFrame += 1
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4)
      if (uploaded && fallbackRef.current) fallbackRef.current.style.opacity = '0'
      if (uploaded) canvas.style.opacity = '1'
    }

    const frame = (now) => {
      if (start < 0) start = now
      const elapsed = now - start
      const progress = Math.min(1, elapsed / motion.fadeInMs)
      render(elapsed, 1 - (1 - progress) ** 3)
      if (running) raf = requestAnimationFrame(frame)
    }

    const startRendering = () => {
      if (running || !uploaded || !visible) return
      if (reduced) {
        render(12000, 1)
        return
      }
      running = true
      raf = requestAnimationFrame(frame)
    }

    const stopRendering = () => {
      running = false
      cancelAnimationFrame(raf)
    }

    wordmark.onload = () => {
      loaded = true
      uploadWordmark()
      startRendering()
    }
    wordmark.src = wordmarkUrl

    const resizeObserver = new ResizeObserver(() => {
      resize()
      if (reduced && uploaded) render(12000, 1)
    })
    resizeObserver.observe(root)
    resize()

    const intersectionObserver = new IntersectionObserver(
      ([entry]) => {
        visible = Boolean(entry?.isIntersecting)
        if (visible) startRendering()
        else stopRendering()
      },
      { threshold: 0 }
    )
    intersectionObserver.observe(root)

    return () => {
      stopRendering()
      resizeObserver.disconnect()
      intersectionObserver.disconnect()
      wordmark.onload = null
      gl.deleteTexture(texture)
      gl.deleteBuffer(buffer)
      gl.deleteProgram(program)
      gl.deleteShader(vertexShader)
      gl.deleteShader(fragmentShader)
    }
  }, [fill, blue, wordmarkOffset])

  return (
    <div
      ref={rootRef}
      className={`ws-hero ${className}`}
      role="img"
      aria-label={label}
      style={fill ? { height: '100%', width: '100%' } : { aspectRatio: HERO_ASPECT }}
    >
      <canvas ref={canvasRef} tabIndex={-1} aria-hidden="true" />
      <span ref={fallbackRef} className="ws-hero__fallback" aria-hidden="true">
        <img src={wordmarkUrl} alt="" />
      </span>
    </div>
  )
}
