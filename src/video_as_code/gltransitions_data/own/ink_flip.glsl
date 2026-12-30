// ink_flip (video-as-code, MIT): the outgoing clip turns into ink on paper as
// its card moves away in 3D, and the incoming one is inked back in. Run by
// frei0r.gltransition (gltransition.c): getFromColor/getToColor, progress,
// ratio; uv is bottom-up.
//
// Each card is a plane seen by a pinhole camera. At z = 0, unturned and at
// scale 1, it fills the frame exactly: x in [-ratio, ratio], y in [-1, 1].
// The ink comes from the clip's own brightness: a texel is either on the
// card or bare paper (what lies behind shows). Three tone layers - light,
// middle, dark - are each a card of their own, a little apart while they
// move.

uniform int variant;       // 0 door, 1 turn, 2 pass, 3 dive, 4 approach
uniform float direction;   // 1, or -1: everything mirrored
uniform float ink;         // 0..1
uniform float perspective; // 0..1
uniform vec3 background;

const float PI = 3.14159265;
const float HALF_PI = 1.57079633;

struct Pose {
    vec3 center;
    float yaw, pitch, roll;
    float scale;
    bool shown;
};

float ramp(float a, float b, float x) { return smoothstep(a, b, x); }

// linear between the keys, held beyond them
float keys3(float t, vec2 a, vec2 b, vec2 c) {
    if (t <= a.x) return a.y;
    if (t <= b.x) return mix(a.y, b.y, (t - a.x) / (b.x - a.x));
    if (t <= c.x) return mix(b.y, c.y, (t - b.x) / (c.x - b.x));
    return c.y;
}

float keys4(float t, vec2 a, vec2 b, vec2 c, vec2 d) {
    return t <= c.x ? keys3(t, a, b, c) : mix(c.y, d.y, clamp((t - c.x) / (d.x - c.x), 0.0, 1.0));
}

// layers: 0 light, 1 middle, 2 dark
float spread(int layer) { return ink * float(layer - 1); }

// ---- the movements ---------------------------------------------------------

// from a to b, between the keys' x
float span(vec2 a, vec2 b, float t) { return mix(a.y, b.y, clamp((t - a.x) / (b.x - a.x), 0.0, 1.0)); }

Pose flat_pose(float scale) { return Pose(vec3(0.0), 0.0, 0.0, 0.0, scale, true); }

Pose outgoing_turn(float t, int layer) {
    float away = ramp(0.0, 0.25, t);
    Pose p = flat_pose(mix(0.9, 0.58, away) - 0.08 * ramp(0.3, 0.5, t));
    p.yaw = mix(0.14, 0.05, away) + HALF_PI * ramp(0.32, 0.52, t);
    p.yaw += spread(layer) * 0.3 * sin(PI * clamp(t / 0.5, 0.0, 1.0));
    p.shown = t < 0.52;
    return p;
}

Pose incoming_turn(float t, int layer) {
    Pose p = flat_pose(mix(0.5, 0.62, ramp(0.5, 0.75, t)));
    p.scale = mix(p.scale, 1.0, ramp(0.78, 1.0, t));
    p.yaw = -HALF_PI * (1.0 - keys4(t, vec2(0.5, 0.0), vec2(0.56, 0.6), vec2(0.66, 0.85), vec2(0.82, 1.0)));
    p.yaw += spread(layer) * 0.35 * sin(PI * clamp((t - 0.5) / 0.45, 0.0, 1.0));
    p.shown = t >= 0.5;
    return p;
}

// a door hinged on its right edge: the hinge drifts to the middle as the card
// backs off, and the card swings past half a turn (showing its back, on the
// right) until it's edge-on again
Pose outgoing_door(float t, int layer) {
    Pose p = flat_pose(mix(0.92, 0.4, ramp(-0.02, 0.2, t)));
    float angle = keys4(t, vec2(0.0, 0.3), vec2(0.15, HALF_PI), vec2(0.48, PI), vec2(0.8, 3.0 * HALF_PI));
    angle += spread(layer) * 0.42 * sin(PI * clamp(t / 0.8, 0.0, 1.0));
    float half_width = ratio * p.scale;
    vec3 along = vec3(cos(angle), 0.0, -sin(angle));
    p.center = vec3(mix(1.15, 0.0, ramp(-0.03, 0.17, t)), 0.0, 0.0) - half_width * along;
    p.yaw = angle;
    p.shown = t < 0.81;
    return p;
}

// the dark tones of door's next sheet come last and on their own: a card that
// turns into view in the middle of the frame, its right side nearer, and grows
// until it fits (sizes and angles as measured on the reference)
Pose incoming_door_darks(float t) {
    float size = t < 0.91 ? keys3(t, vec2(0.82, 0.39), vec2(0.87, 0.41), vec2(0.91, 0.43))
               : t < 0.98 ? keys4(t, vec2(0.91, 0.43), vec2(0.94, 0.53), vec2(0.96, 0.62), vec2(0.98, 0.81))
               : span(vec2(0.98, 0.81), vec2(1.0, 1.0), t);
    float turned = t < 0.91 ? keys3(t, vec2(0.82, 1.43), vec2(0.87, 1.15), vec2(0.91, 0.9))
                 : keys4(t, vec2(0.91, 0.9), vec2(0.94, 0.64), vec2(0.96, 0.48), vec2(1.0, 0.0));
    Pose p = flat_pose(size);
    p.yaw = -turned;
    p.shown = t >= 0.8;
    return p;
}

// the next sheet and the leaving card are two faces of one box: they share an
// upright edge, which stays in the middle until the end drifts it right to
// where the sheet lands. The darker tones turn round that edge, from behind
// (their angles as measured on the reference: a little behind a rigid box);
// the light one already waits flat
Pose incoming_door(float t, int layer) {
    if (layer == 2) return incoming_door_darks(t);
    float size = span(vec2(0.9, 0.52), vec2(0.95, 0.58), t);
    size = t > 0.95 ? span(vec2(0.95, 0.58), vec2(0.97, 0.65), t) : size;
    size = t > 0.97 ? span(vec2(0.97, 0.65), vec2(0.985, 0.76), t) : size;
    size = t > 0.985 ? span(vec2(0.985, 0.76), vec2(1.0, 1.0), t) : size;
    float x = span(vec2(0.65, -0.14), vec2(0.8, -0.43), t); // (in half widths)
    x = t > 0.85 ? span(vec2(0.85, -0.41), vec2(0.9, -0.34), t) : x;
    x = t > 0.9 ? span(vec2(0.9, -0.34), vec2(0.95, -0.24), t) : x;
    x = t > 0.95 ? span(vec2(0.95, -0.24), vec2(0.985, -0.12), t) : x;
    x = t > 0.985 ? span(vec2(0.985, -0.12), vec2(1.0, 0.0), t) : x;
    float edge = mix(0.0, x + size, ramp(0.74, 0.82, t));
    size = mix(0.4, size, ramp(0.7, 0.8, t)); // (as tall as the leaving card)
    Pose p = flat_pose(size);
    p.yaw = layer == 0 ? 0.0 : -keys4(t, vec2(0.6, 1.5), vec2(0.67, 1.2), vec2(0.72, 0.55), vec2(0.77, 0.0));
    vec3 along = vec3(cos(p.yaw), 0.0, -sin(p.yaw));
    p.center = vec3(edge * ratio, 0.0, 0.0) - ratio * size * along;
    p.shown = t >= (layer == 0 ? 0.58 : 0.6);
    return p;
}

// approach: it backs off down the middle, slowly at first
Pose outgoing_approach(float t, int layer) {
    float size = t < 0.18 ? span(vec2(0.0, 1.0), vec2(0.18, 0.96), t)
               : t < 0.34 ? span(vec2(0.18, 0.96), vec2(0.34, 0.80), t)
               : t < 0.50 ? span(vec2(0.34, 0.80), vec2(0.50, 0.53), t)
               : t < 0.66 ? span(vec2(0.50, 0.53), vec2(0.66, 0.30), t)
               : span(vec2(0.66, 0.30), vec2(0.82, 0.18), t);
    Pose p = flat_pose(size);
    p.yaw = spread(layer) * 0.12 * sin(PI * clamp(t / 0.8, 0.0, 1.0));
    p.shown = t < 0.82;
    return p;
}

// dive: a tilted plane crosses in from the upper left, over it, and levels out
Pose incoming_dive(float t, int layer) {
    float here = ramp(0.4, 0.78, t);
    float away = 1.0 - here;
    Pose p = flat_pose(1.0);
    p.center = vec3(-2.0, 1.3, 0.7) * away * away;
    p.yaw = 0.85 * away + spread(layer) * 0.3 * away;
    p.pitch = 0.35 * away;
    p.roll = -0.42 * away;
    p.shown = t >= 0.42;
    return p;
}

// approach: the next one comes from just in front of the camera, a little
// turned and raised, and settles into the frame (as measured on the reference)
float along(float t, float a, float b, float c, float d, float e, float f) {
    if (t < 0.54) return span(vec2(0.46, a), vec2(0.54, b), t);
    if (t < 0.58) return span(vec2(0.54, b), vec2(0.58, c), t);
    if (t < 0.66) return span(vec2(0.58, c), vec2(0.66, d), t);
    if (t < 0.74) return span(vec2(0.66, d), vec2(0.74, e), t);
    if (t < 0.86) return span(vec2(0.74, e), vec2(0.86, f), t);
    return f * (1.0 - clamp((t - 0.86) / 0.12, 0.0, 1.0));
}

Pose incoming_front(float t, int layer) {
    Pose p = flat_pose(1.0);
    // (it comes into view a touch later than the path measured further on says)
    float u = t - 0.045 * (1.0 - ramp(0.52, 0.58, t));
    p.center = vec3(0.0, along(u, 0.12, 0.18, 0.22, 0.18, 0.07, 0.02), along(u, 3.0, 2.17, 1.7, 0.97, 0.37, 0.12));
    p.yaw = along(u, -0.64, -0.51, -0.43, -0.28, -0.15, -0.02);
    p.yaw += spread(layer) * 0.12 * (1.0 - ramp(0.55, 0.82, t));
    p.pitch = along(u, 0.6, 0.38, 0.2, 0.0, -0.2, -0.19);
    p.roll = along(u, -0.12, -0.08, -0.02, 0.03, 0.03, 0.0);
    p.shown = u >= 0.46;
    return p;
}

// pass: the card backs off to half its size, then tips over and leaves past
// the upper left corner, coming at the camera
Pose outgoing_pass(float t, int layer) {
    Pose p = flat_pose(mix(0.95, 0.55, ramp(-0.02, 0.07, t)) - 0.1 * ramp(0.07, 0.25, t));
    float gone = ramp(0.24, 0.64, t);
    p.center = vec3(-2.3, 1.2, 1.4) * gone + vec3(0.0, 0.08, 0.0);
    // the lighter tones slide off their own way
    p.center.xy += spread(layer) * vec2(0.38, 0.3) * sin(PI * clamp(t / 0.56, 0.0, 1.0));
    p.yaw = 0.9 * ramp(0.23, 0.45, t) + spread(layer) * 0.25 * ramp(0.05, 0.4, t);
    p.roll = 0.45 * ramp(0.23, 0.45, t);
    p.shown = t < 0.62;
    return p;
}

// and the next one sweeps in from the right, steeply turned, and settles
Pose incoming_pass(float t, int layer) {
    float here = ramp(0.4, 0.7, t);
    float apart = 1.0 - ramp(0.9, 1.0, t);
    Pose p = flat_pose(mix(0.72, 1.0, ramp(0.9, 1.0, t)));
    p.scale *= 1.0 - spread(layer) * 0.32 * apart;
    p.center = vec3(2.2, -0.2, 0.8) * (1.0 - here);
    p.yaw = -1.3 * (1.0 - here) - spread(layer) * 0.25 * (1.0 - ramp(0.6, 0.85, t));
    p.roll = -0.4 * (1.0 - here);
    p.shown = t >= 0.4;
    return p;
}

// dive and approach: the card just backs off, small, into the middle
Pose outgoing_recede(float t, int layer, float to) {
    Pose p = flat_pose(mix(0.96, to, ramp(0.05, 0.5, t)));
    p.center.y = 0.03 * ramp(0.05, 0.5, t);
    p.yaw = spread(layer) * 0.12 * sin(PI * clamp(t / 0.8, 0.0, 1.0));
    p.shown = t < 0.82;
    return p;
}

Pose outgoing_pose(int v, float t, int layer) {
    if (v == 0) return outgoing_door(t, layer);
    if (v == 2) return outgoing_pass(t, layer);
    if (v == 3) return outgoing_recede(t, layer, 0.5);
    if (v == 4) return outgoing_approach(t, layer);
    return outgoing_turn(t, layer);
}

Pose incoming_pose(int v, float t, int layer) {
    if (v == 0) return incoming_door(t, layer);
    if (v == 2) return incoming_pass(t, layer);
    if (v == 3) return incoming_dive(t, layer);
    if (v == 4) return incoming_front(t, layer);
    return incoming_turn(t, layer);
}

// when each movement's outgoing card has lost every tone, and when its
// incoming one begins to get them back
float outgoing_end(int v) { return v == 0 ? 0.88 : (v == 1 ? 0.62 : (v == 2 ? 0.68 : 0.82)); }
float incoming_start(int v) { return v == 0 ? 0.5 : (v == 2 ? 0.45 : 0.48); }
// whether the incoming card gets its shadows back before its highlights
bool shadows_first(int v) { return v == 1 || v >= 3; }

// ---- the ink -------------------------------------------------------------

float luma_of(vec3 c) { return dot(c, vec3(0.299, 0.587, 0.114)); }

int tone_of(float luma) { return luma > 0.62 ? 0 : (luma > 0.34 ? 1 : 2); }

// the harder colours of a print
vec3 printed(vec3 c, float amount) {
    vec3 hard = clamp((c - 0.5) * 1.25 + 0.52, 0.0, 1.0);
    hard = mix(hard, floor(hard * 6.0 + 0.5) / 6.0, 0.5);
    return mix(c, hard, amount);
}

// white lines along the contours of equal brightness, `width` of each band
bool contour(float luma, float width) {
    return luma > 0.22 && fract(luma * 11.0) < width;
}

// The clip's ink at uv, or false for bare paper.
bool outgoing_ink(vec2 uv, float t, out vec3 color) {
    vec4 texel = getFromColor(uv);
    float luma = luma_of(texel.rgb);
    float end = outgoing_end(variant);
    // tones go from the lightest down
    float limit = mix(1.01, -0.01, pow(clamp(t / end, 0.0, 1.0), 1.7));
    float width = 0.45 * ramp(0.0, 0.25, t) + 0.05;
    color = printed(texel.rgb, ink * ramp(0.0, 0.1, t));
    if (texel.a < 0.5) return false;
    if (ink > 0.0 && (luma > mix(1.01, limit, ink) || contour(luma, width * ink))) return false;
    return true;
}

// the share of each tone door's next sheet still lacks, as measured on the
// reference: the darkest arrives last, and only all of it at the very end
float door_lacks(int tone, float t) {
    float a = tone == 0 ? 0.82 : (tone == 1 ? 0.74 : 0.8);
    float b = tone == 0 ? 0.57 : (tone == 1 ? 0.64 : 0.81);
    float c = tone == 0 ? 0.17 : (tone == 1 ? 0.26 : 0.42);
    float d = tone == 0 ? 0.06 : (tone == 1 ? 0.07 : 0.32);
    if (t < 0.7) return a;
    if (t < 0.8) return span(vec2(0.7, a), vec2(0.8, b), t);
    if (t < 0.91) return span(vec2(0.8, b), vec2(0.91, c), t);
    if (t < 0.95) return span(vec2(0.91, c), vec2(0.95, d), t);
    return span(vec2(0.95, d), vec2(1.0, 0.0), t);
}

bool incoming_ink(vec2 uv, float t, out vec3 color) {
    vec4 texel = getToColor(uv);
    float luma = luma_of(texel.rgb);
    float start = incoming_start(variant);
    float width = 0.45 * (1.0 - ramp(0.72, 1.0, t));
    color = printed(texel.rgb, ink * (1.0 - ramp(0.85, 1.0, t)));
    if (texel.a < 0.5) return false;
    if (ink <= 0.0) return true;
    bool missing;
    if (variant == 0) {
        // torn along the lines of equal brightness, a band at a time
        // (of a blurred picture: big smooth holes, not specks; at the top of each
        // band, so that flat black stays whole)
        float around = 0.0;
        for (int i = 0; i < 9; i++)
            around += luma_of(getToColor(uv + vec2(i % 3 - 1, i / 3 - 1) * vec2(0.012 / ratio, 0.012)).rgb) / 9.0;
        // (nothing of it to begin with: it comes in while the card still swings)
        float lacks = mix(1.0, door_lacks(tone_of(around), t), ramp(0.58, 0.72, t));
        missing = fract(around * 3.0) > 1.0 - lacks * ink;
        // (only the light tone is washed out: the others already show how the box turns)
        float wash = tone_of(around) == 0 ? 0.55 : 0.25;
        color = mix(color, background, wash * (1.0 - ramp(0.6, 0.9, t)) * ink);
        return !missing;
    } else if (shadows_first(variant)) {
        // from the darkest up, the highlights last
        missing = luma > mix(1.01, mix(0.42, 1.01, ramp(start, 0.93, t)), ink);
    } else {
        // the lightest first, washed out, the darkest last
        // (pass's stays torn until the very end)
        float done = variant == 2 ? 1.0 : 0.93;
        missing = luma < mix(-0.01, mix(1.0, -0.01, pow(ramp(start, done, t), variant == 2 ? 0.65 : 1.0)), ink);
        float wash = variant == 2 ? 0.3 : 0.55;
        color = mix(color, background, wash * (1.0 - ramp(start + 0.1, 0.9, t)) * ink);
    }
    return !(missing || contour(luma, width * ink));
}

// ---- the camera --------------------------------------------------------------

float camera_distance() { return mix(6.5, 1.5, perspective) ; }

// the camera looks a little down while the cards are away: what comes near
// drops, what goes far rises
float camera_tilt(float t) { return 0.27 * ramp(0.0, 0.12, t) * (1.0 - ramp(0.82, 0.98, t)); }

vec3 tilted(vec3 v, float a) {
    return vec3(v.x, cos(a) * v.y + sin(a) * v.z, -sin(a) * v.y + cos(a) * v.z);
}

// Where the ray through screen point s meets a card: uv on it, and how far.
bool hit(Pose pose, vec2 s, float t, out vec2 uv, out float far) {
    float d = camera_distance();
    float a = camera_tilt(t);
    vec3 origin = tilted(vec3(0.0, 0.0, d), a);
    vec3 ray = tilted(vec3(s, -d), a);
    mat3 roll = mat3(cos(pose.roll), sin(pose.roll), 0.0, -sin(pose.roll), cos(pose.roll), 0.0, 0.0, 0.0, 1.0);
    mat3 yaw = mat3(cos(pose.yaw), 0.0, -sin(pose.yaw), 0.0, 1.0, 0.0, sin(pose.yaw), 0.0, cos(pose.yaw));
    mat3 pitch = mat3(1.0, 0.0, 0.0, 0.0, cos(pose.pitch), sin(pose.pitch), 0.0, -sin(pose.pitch), cos(pose.pitch));
    mat3 turn = roll * yaw * pitch;
    vec3 right = turn * vec3(1.0, 0.0, 0.0), up = turn * vec3(0.0, 1.0, 0.0);
    vec3 normal = cross(right, up);
    float facing = dot(ray, normal);
    if (abs(facing) < 1e-5) return false;
    far = dot(pose.center - origin, normal) / facing;
    if (far <= 0.05) return false;
    vec3 point = origin + far * ray - pose.center;
    vec2 local = vec2(dot(point, right) / (ratio * pose.scale), dot(point, up) / pose.scale);
    if (abs(local.x) > 1.0 || abs(local.y) > 1.0) return false;
    uv = vec2(local.x * direction, local.y) * 0.5 + 0.5;
    return true;
}

// the floor's faint shadow, under where the card stands
vec3 paper(vec2 s, float t) {
    float away = ramp(0.02, 0.15, t) * (1.0 - ramp(0.8, 0.95, t));
    float depth = clamp((-0.5 - s.y) / 0.3, 0.0, 1.0); // 0 at the back edge
    float inside = step(-0.8, s.y) * step(s.y, -0.5) * step(abs(s.x), 0.7 + 0.25 * depth);
    return background * (1.0 - 0.018 * away * inside);
}

vec4 transition(vec2 uv) {
    if (progress <= 0.0) return getFromColor(uv);
    if (progress >= 1.0) return getToColor(uv);
    float t = progress;
    vec2 s = (uv * 2.0 - 1.0) * vec2(ratio, 1.0);
    s.x *= direction;

    vec3 color = paper(s, t);
    float nearest = 1e9;
    // (with no ink there are no layers: one whole card each way)
    for (int layer = ink > 0.0 ? 0 : 1; layer < (ink > 0.0 ? 3 : 2); layer++) {
        for (int side = 0; side < 2; side++) {
            Pose pose = side == 0 ? outgoing_pose(variant, t, layer) : incoming_pose(variant, t, layer);
            if (!pose.shown) continue;
            vec2 at;
            float far;
            // (the incoming card wins a tie)
            if (!hit(pose, s, t, at, far)) continue;
            // (dive's and approach's incoming card passes over the other)
            if (side == 1 && variant >= 3) far = 0.0;
            if (far > nearest + (side == 1 ? 1e-4 : -1e-4)) continue;
            vec3 got;
            bool inked = side == 0 ? outgoing_ink(at, t, got) : incoming_ink(at, t, got);
            if (!inked) continue;
            if (ink > 0.0 && tone_of(luma_of((side == 0 ? getFromColor(at) : getToColor(at)).rgb)) != layer) continue;
            color = got;
            nearest = far;
        }
    }
    return vec4(color, 1.0);
}
