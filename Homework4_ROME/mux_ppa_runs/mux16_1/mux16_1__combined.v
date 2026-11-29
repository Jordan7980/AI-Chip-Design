module mux2_1(input wire in1, input wire in2, input wire select, output wire out);
  assign out = select ? in2 : in1;
endmodule
module mux4_1(input [1:0] sel, input [3:0] in, output reg out);
always @* begin
    out = in[sel];
end
endmodule
module mux8_1(input [2:0] sel, input [7:0] in, output reg out);
always @* begin
    out = in[sel];
end
endmodule
module mux16_1(input [3:0] sel, input [15:0] in, output reg out);
always @* begin
    case (sel)
        4'h0: out = in[0];
        4'h1: out = in[1];
        4'h2: out = in[2];
        4'h3: out = in[3];
        4'h4: out = in[4];
        4'h5: out = in[5];
        4'h6: out = in[6];
        4'h7: out = in[7];
        4'h8: out = in[8];
        4'h9: out = in[9];
        4'hA: out = in[10];
        4'hB: out = in[11];
        4'hC: out = in[12];
        4'hD: out = in[13];
        4'hE: out = in[14];
        default: out = in[15];
    endcase
end
endmodule
