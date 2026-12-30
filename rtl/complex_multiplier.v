// =============================================================================
// Module: complex_multiplier
// Description:
//   3-stage pipelined signed fixed-point complex multiplier:
//     (a_re + j*a_im) * (w_re + j*w_im)
//   with clock-enable (stall) support, configurable 4-mult or 3-mult Gauss
//   architecture, rounding, saturation, and overflow detection.
//
// Parameters:
//   DATA_W         : Input/output sample width (e.g. 16 for Q1.15, 24 for Q1.23)
//   TW_W           : Twiddle width (e.g. 16 for Q1.15, 24 for Q1.23)
//   ROUND_MODE     : 0=trunc, 1=half-up, 2=half-to-even (default)
//   SAT_EN         : 1=saturate (default), 0=wraparound
//   USE_GAUSS_MULT : 0=standard 4-multiplier (default), 1=3-multiplier Gauss
//
// Pipeline latency: 3 clock cycles when `en` is high.
// =============================================================================
`timescale 1ns/1ps

module complex_multiplier #(
    parameter integer DATA_W         = 16,
    parameter integer TW_W           = 16,
    parameter integer ROUND_MODE     = 2,
    parameter integer SAT_EN         = 1,
    parameter integer USE_GAUSS_MULT = 0
) (
    input  wire                      clk,
    input  wire                      rst,
    input  wire                      en,
    input  wire                      in_valid,
    input  wire signed [DATA_W-1:0]  a_re,
    input  wire signed [DATA_W-1:0]  a_im,
    input  wire signed [TW_W-1:0]    w_re,
    input  wire signed [TW_W-1:0]    w_im,
    output reg                       out_valid,
    output reg  signed [DATA_W-1:0]  out_re,
    output reg  signed [DATA_W-1:0]  out_im,
    output reg                       overflow
);
    localparam integer SUM_W = (USE_GAUSS_MULT != 0) ? (DATA_W + TW_W + 2)
                                                     : (DATA_W + TW_W + 1);

    reg s1_valid;
    reg s2_valid;
    reg signed [SUM_W-1:0] s2_re;
    reg signed [SUM_W-1:0] s2_im;

    wire signed [DATA_W-1:0] scaled_re;
    wire signed [DATA_W-1:0] scaled_im;
    wire ovf_re;
    wire ovf_im;

    generate
        if (USE_GAUSS_MULT != 0) begin : gen_gauss
            // 3-multiplier Gauss algorithm:
            //   k1 = w_re * (a_re + a_im)
            //   k2 = a_re * (w_im - w_re)
            //   k3 = a_im * (w_re + w_im)
            //   out_re = k1 - k3,  out_im = k1 + k2
            localparam integer KW = DATA_W + TW_W + 1;
            reg signed [KW-1:0] k1_r, k2_r, k3_r;

            wire signed [DATA_W:0] a_sum = {a_re[DATA_W-1], a_re} + {a_im[DATA_W-1], a_im};
            wire signed [TW_W:0]   w_dif = {w_im[TW_W-1], w_im}   - {w_re[TW_W-1], w_re};
            wire signed [TW_W:0]   w_sum = {w_re[TW_W-1], w_re}   + {w_im[TW_W-1], w_im};

            always @(posedge clk) begin
                if (rst) begin
                    s1_valid <= 1'b0;
                    s2_valid <= 1'b0;
                    k1_r     <= {KW{1'b0}};
                    k2_r     <= {KW{1'b0}};
                    k3_r     <= {KW{1'b0}};
                    s2_re    <= {SUM_W{1'b0}};
                    s2_im    <= {SUM_W{1'b0}};
                end else if (en) begin
                    // Stage 1: Three products
                    s1_valid <= in_valid;
                    k1_r     <= w_re * a_sum;
                    k2_r     <= a_re * w_dif;
                    k3_r     <= a_im * w_sum;

                    // Stage 2: Combine into real/imag with guard bit
                    s2_valid <= s1_valid;
                    s2_re    <= {k1_r[KW-1], k1_r} - {k3_r[KW-1], k3_r};
                    s2_im    <= {k1_r[KW-1], k1_r} + {k2_r[KW-1], k2_r};
                end
            end
        end else begin : gen_4mult
            // Standard 4-multiplier complex product (maps cleanly to 4 DSP slices)
            localparam integer PW = DATA_W + TW_W;
            reg signed [PW-1:0] p1_r, p2_r, p3_r, p4_r;

            always @(posedge clk) begin
                if (rst) begin
                    s1_valid <= 1'b0;
                    s2_valid <= 1'b0;
                    p1_r     <= {PW{1'b0}};
                    p2_r     <= {PW{1'b0}};
                    p3_r     <= {PW{1'b0}};
                    p4_r     <= {PW{1'b0}};
                    s2_re    <= {SUM_W{1'b0}};
                    s2_im    <= {SUM_W{1'b0}};
                end else if (en) begin
                    // Stage 1: Four real multiplications
                    s1_valid <= in_valid;
                    p1_r     <= a_re * w_re;
                    p2_r     <= a_im * w_im;
                    p3_r     <= a_re * w_im;
                    p4_r     <= a_im * w_re;

                    // Stage 2: Complex add/sub with 1 guard bit against (-min)*(-min)+(-min)*(-min)
                    s2_valid <= s1_valid;
                    s2_re    <= {p1_r[PW-1], p1_r} - {p2_r[PW-1], p2_r};
                    s2_im    <= {p3_r[PW-1], p3_r} + {p4_r[PW-1], p4_r};
                end
            end
        end
    endgenerate

    // Combinational round-shift by (TW_W - 1) and saturate to DATA_W
    fxp_scale #(
        .IN_W       (SUM_W),
        .SHIFT      (TW_W - 1),
        .OUT_W      (DATA_W),
        .ROUND_MODE (ROUND_MODE),
        .SAT_EN     (SAT_EN)
    ) u_scale_re (
        .in_data  (s2_re),
        .out_data (scaled_re),
        .overflow (ovf_re)
    );

    fxp_scale #(
        .IN_W       (SUM_W),
        .SHIFT      (TW_W - 1),
        .OUT_W      (DATA_W),
        .ROUND_MODE (ROUND_MODE),
        .SAT_EN     (SAT_EN)
    ) u_scale_im (
        .in_data  (s2_im),
        .out_data (scaled_im),
        .overflow (ovf_im)
    );

    // Stage 3: Output register
    always @(posedge clk) begin
        if (rst) begin
            out_valid <= 1'b0;
            out_re    <= {DATA_W{1'b0}};
            out_im    <= {DATA_W{1'b0}};
            overflow  <= 1'b0;
        end else if (en) begin
            out_valid <= s2_valid;
            out_re    <= scaled_re;
            out_im    <= scaled_im;
            overflow  <= s2_valid & (ovf_re | ovf_im);
        end
    end
endmodule
