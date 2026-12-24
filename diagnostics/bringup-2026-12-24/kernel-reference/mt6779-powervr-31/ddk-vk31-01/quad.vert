#version 450
const vec2 corner[3] = vec2[](vec2(-1,-1), vec2(-1,3), vec2(3,-1));
void main() {
    gl_Position = vec4(corner[gl_VertexIndex], 0.0, 1.0);
}
