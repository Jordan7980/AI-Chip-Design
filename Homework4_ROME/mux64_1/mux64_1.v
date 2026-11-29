module mux64_1(input [5:0] sel, input [63:0] in, output reg out);
  wire out_lo;
  wire out_hi;

  mux32_1 u_lo (.sel(sel[4:0]), .in(in[31:0]),  .out(out_lo));
  mux32_1 u_hi (.sel(sel[4:0]), .in(in[63:32]), .out(out_hi));

  always @(*) begin
    out = sel[5] ? out_hi : out_lo;
  end
endmodule
