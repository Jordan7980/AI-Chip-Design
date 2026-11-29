module mux32_1(input [4:0] sel, input [31:0] in, output reg out);

wire out_lo;
wire out_hi;

mux16_1 u_lo (.sel(sel[3:0]), .in(in[15:0]),  .out(out_lo));
mux16_1 u_hi (.sel(sel[3:0]), .in(in[31:16]), .out(out_hi));

always @* begin
    case (sel[4])
        1'b0: out = out_lo;
        1'b1: out = out_hi;
        default: out = 1'b0;
    endcase
end

endmodule
