#version 450
layout(location=0) out vec4 rgba;
layout(push_constant) uniform Frame { uint reverse; } f;
const vec3 colors[4] = vec3[](
    vec3(3, 1, 0), vec3(233, 120, 57),
    vec3(242, 230, 223), vec3(128, 50, 25));
void main() {
    uvec2 p = uvec2(gl_FragCoord.xy);
    uint part = (p.x >= 64u ? 1u : 0u) | (p.y >= 48u ? 2u : 0u);
    rgba = vec4(colors[part ^ f.reverse] / 255.0, 1.0);
}
