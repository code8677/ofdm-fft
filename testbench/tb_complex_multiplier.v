// =============================================================================
// Testbench: tb_complex_multiplier
// Verifies 4-mult and 3-mult Gauss complex multipliers against an exact
// integer golden task including round-half-to-even, saturation, corner cases,
// synchronous reset, and clock-enable stall.
// =============================================================================
`timescale 1ns/1ps

module tb_complex_multiplier;
    localparam integer DATA_W = 16;
    localparam integer TW_W   = 16;
    localparam integer SHIFT  = TW_W - 1;

    reg                      clk;
    reg                      rst;
    reg                      en;
    reg                      in_valid;
    reg  signed [DATA_W-1:0] a_re, a_im;
    reg  signed [TW_W-1:0]   w_re, w_im;

    wire                     v_4m, v_gm;
    wire signed [DATA_W-1:0] re_4m, im_4m, re_gm, im_gm;
    wire                     ovf_4m, ovf_gm;

    complex_multiplier #(
        .DATA_W(DATA_W), .TW_W(TW_W), .ROUND_MODE(2), .SAT_EN(1), .USE_GAUSS_MULT(0)
    ) dut_4m (
        .clk(clk), .rst(rst), .en(en), .in_valid(in_valid),
        .a_re(a_re), .a_im(a_im), .w_re(w_re), .w_im(w_im),
        .out_valid(v_4m), .out_re(re_4m), .out_im(im_4m), .overflow(ovf_4m)
    );

    complex_multiplier #(
        .DATA_W(DATA_W), .TW_W(TW_W), .ROUND_MODE(2), .SAT_EN(1), .USE_GAUSS_MULT(1)
    ) dut_gm (
        .clk(clk), .rst(rst), .en(en), .in_valid(in_valid),
        .a_re(a_re), .a_im(a_im), .w_re(w_re), .w_im(w_im),
        .out_valid(v_gm), .out_re(re_gm), .out_im(im_gm), .overflow(ovf_gm)
    );

    initial clk = 1'b0;
    always #5 clk = ~clk;

    // Exact round-half-to-even + saturate reference function
    task automatic ref_cmult;
        input  signed [15:0] ar, ai, wr, wi;
        output signed [15:0] yr, yi;
        output               ovf;
        reg signed [63:0] sr, si, qr, qi, fr, fi, rr, ri;
        reg signed [63:0] half;
        reg ovr, ovi;
        begin
            half = 64'sd1 << (SHIFT - 1);
            sr = ($signed(ar) * $signed(wr)) - ($signed(ai) * $signed(wi));
            si = ($signed(ar) * $signed(wi)) + ($signed(ai) * $signed(wr));

            qr = sr >>> SHIFT; fr = sr & ((64'sd1 << SHIFT) - 1);
            if (fr > half || (fr == half && qr[0])) rr = qr + 1; else rr = qr;

            qi = si >>> SHIFT; fi = si & ((64'sd1 << SHIFT) - 1);
            if (fi > half || (fi == half && qi[0])) ri = qi + 1; else ri = qi;

            ovr = 0; ovi = 0;
            if (rr > 32767)  begin rr = 32767;  ovr = 1; end
            if (rr < -32768) begin rr = -32768; ovr = 1; end
            if (ri > 32767)  begin ri = 32767;  ovi = 1; end
            if (ri < -32768) begin ri = -32768; ovi = 1; end

            yr  = rr[15:0];
            yi  = ri[15:0];
            ovf = ovr | ovi;
        end
    endtask

    integer errors = 0;
    integer checked = 0;
    integer k;

    // Scoreboard queue for 3-cycle pipeline verification
    reg signed [15:0] exp_re [0:2];
    reg signed [15:0] exp_im [0:2];
    reg               exp_ov [0:2];
    reg               exp_v  [0:2];

    task automatic step_and_check;
        input in_v;
        input signed [15:0] ar, ai, wr, wi;
        reg signed [15:0] gr, gi;
        reg gov;
        begin
            in_valid = in_v;
            a_re = ar; a_im = ai; w_re = wr; w_im = wi;
            #1;
            if (v_4m !== exp_v[2] || v_gm !== exp_v[2]) begin
                $display("FAIL valid mismatch: 4m=%b gm=%b exp=%b", v_4m, v_gm, exp_v[2]);
                errors = errors + 1;
            end else if (exp_v[2]) begin
                if (re_4m !== exp_re[2] || im_4m !== exp_im[2] || ovf_4m !== exp_ov[2]) begin
                    $display("FAIL 4-mult: got (%0d,%0d) ovf=%b exp (%0d,%0d) ovf=%b",
                             re_4m, im_4m, ovf_4m, exp_re[2], exp_im[2], exp_ov[2]);
                    errors = errors + 1;
                end
                if (re_gm !== exp_re[2] || im_gm !== exp_im[2] || ovf_gm !== exp_ov[2]) begin
                    $display("FAIL 3-mult Gauss: got (%0d,%0d) ovf=%b exp (%0d,%0d) ovf=%b",
                             re_gm, im_gm, ovf_gm, exp_re[2], exp_im[2], exp_ov[2]);
                    errors = errors + 1;
                end
                checked = checked + 1;
            end
            @(posedge clk);
            if (en) begin
                ref_cmult(ar, ai, wr, wi, gr, gi, gov);
                exp_v[2]  = exp_v[1];  exp_v[1]  = exp_v[0];  exp_v[0]  = in_v;
                exp_re[2] = exp_re[1]; exp_re[1] = exp_re[0]; exp_re[0] = gr;
                exp_im[2] = exp_im[1]; exp_im[1] = exp_im[0]; exp_im[0] = gi;
                exp_ov[2] = exp_ov[1]; exp_ov[1] = exp_ov[0]; exp_ov[0] = gov;
            end
        end
    endtask

    integer seed = 32'h12345678;
    reg signed [15:0] ra, rb, rc, rd;

    initial begin
        $dumpfile("simulation/waveforms/tb_complex_multiplier.vcd");
        $dumpvars(0, tb_complex_multiplier);

        rst = 1; en = 1; in_valid = 0;
        a_re = 0; a_im = 0; w_re = 0; w_im = 0;
        for (k = 0; k < 3; k = k + 1) begin
            exp_v[k] = 0; exp_re[k] = 0; exp_im[k] = 0; exp_ov[k] = 0;
        end
        repeat (3) @(posedge clk);
        rst = 0;

        // Directed corner cases including overflow (-32768 * -32768 + -32768 * -32768)
        step_and_check(1, 16'sd32767, 16'sd0,      16'sd32767, 16'sd0);
        step_and_check(1, -16'sd32768, -16'sd32768, -16'sd32768, 16'sd32767);
        step_and_check(1, -16'sd32768, 16'sd32767,  -16'sd32768, -16'sd32768);
        step_and_check(1, 16'sd23170, 16'sd23170,   16'sd23170, -16'sd23170);
        step_and_check(1, 16'sd1, 16'sd1,           16'sd16384, 16'sd16384); // tie test

        // Random sweep with occasional stall (en = 0) and bubbles (in_valid = 0)
        for (k = 0; k < 200; k = k + 1) begin
            ra = $random(seed); rb = $random(seed);
            rc = $random(seed); rd = $random(seed);
            if (k % 17 == 0) begin
                en = 0;
                step_and_check(1, ra, rb, rc, rd);
                step_and_check(0, 0, 0, 0, 0);
                en = 1;
            end
            step_and_check((k % 11 != 0), ra, rb, rc, rd);
        end

        // Flush pipeline
        repeat (4) step_and_check(0, 0, 0, 0, 0);

        if (errors == 0)
            $display("PASS: tb_complex_multiplier (%0d vectors checked, 4-mult & 3-mult Gauss bit-exact)", checked);
        else
            $display("FAIL: tb_complex_multiplier (%0d errors)", errors);
        $finish;
    end
endmodule
