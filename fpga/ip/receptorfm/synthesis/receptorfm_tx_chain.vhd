-- receptorfm_tx_chain.vhd
--
-- Cadena de transmision de receptorFM: lo que se mete entre el fifo_reader de
-- tx.vhd y dac_streams.
--
--   in_i/in_q/in_valid
--     -> cic_interpolator (I) \
--     -> cic_interpolator (Q) /  subida de tasa dentro de la placa
--     -> nco_mixer               traslacion sin retunear
--     -> out_i/out_q/out_valid
--
-- CONTRAPRESION: EL DETALLE QUE IMPORTA
--   El fifo_reader de Nuand NO tiene contrapresion sobre out_samples: lee del
--   FIFO al ritmo de tx_clock siempre que data_req este alto. El interpolador
--   si puede estar ocupado. Por eso este bloque saca `in_ready` y en tx.vhd se
--   usa para GATEAR el data_req que se le pasa al reader. Sin ese gateado el
--   reader seguiria sacando muestras que el interpolador no puede aceptar y
--   se perderian en silencio.
--
--   Con interpolation=1 el interpolador esta siempre listo, asi que in_ready
--   se queda alto y el reader funciona exactamente como hoy.
--
-- GANANCIA
--   Vista desde la tasa baja, la ganancia del interpolador es R^(N-1), NO
--   R^N: el relleno de ceros reparte las lineas espectrales. El software lo
--   compensa con out_shift.

library ieee;
    use ieee.std_logic_1164.all;
    use ieee.numeric_std.all;

entity receptorfm_tx_chain is
    generic (
        SAMPLE_WIDTH : positive := 16;
        N_STAGES     : positive := 4;
        M_DELAY      : positive := 1;
        R_MAX        : positive := 64
    );
    port (
        clock         : in  std_logic;
        reset         : in  std_logic;

        interpolation : in  unsigned(15 downto 0);
        out_shift     : in  unsigned(7 downto 0);
        dphase        : in  signed(15 downto 0);

        in_i          : in  signed(SAMPLE_WIDTH-1 downto 0);
        in_q          : in  signed(SAMPLE_WIDTH-1 downto 0);
        in_valid      : in  std_logic;
        --! Gatea el data_req que se le da al fifo_reader (ver arriba).
        in_ready      : out std_logic;

        out_i         : out signed(SAMPLE_WIDTH-1 downto 0);
        out_q         : out signed(SAMPLE_WIDTH-1 downto 0);
        out_valid     : out std_logic
    );
end entity;

architecture arch of receptorfm_tx_chain is

    signal int_i       : signed(SAMPLE_WIDTH-1 downto 0);
    signal int_q       : signed(SAMPLE_WIDTH-1 downto 0);
    signal int_valid_i : std_logic;
    signal int_valid_q : std_logic;
    signal ready_i     : std_logic;
    signal ready_q     : std_logic;

begin

    U_cic_i : entity work.cic_interpolator
        generic map (
            N_STAGES     => N_STAGES,
            M_DELAY      => M_DELAY,
            R_MAX        => R_MAX,
            INPUT_WIDTH  => SAMPLE_WIDTH,
            OUTPUT_WIDTH => SAMPLE_WIDTH
        )
        port map (
            clock         => clock,
            reset         => reset,
            interpolation => interpolation,
            out_shift     => out_shift,
            in_sample     => in_i,
            in_valid      => in_valid,
            in_ready      => ready_i,
            out_sample    => int_i,
            out_valid     => int_valid_i
        );

    U_cic_q : entity work.cic_interpolator
        generic map (
            N_STAGES     => N_STAGES,
            M_DELAY      => M_DELAY,
            R_MAX        => R_MAX,
            INPUT_WIDTH  => SAMPLE_WIDTH,
            OUTPUT_WIDTH => SAMPLE_WIDTH
        )
        port map (
            clock         => clock,
            reset         => reset,
            interpolation => interpolation,
            out_shift     => out_shift,
            in_sample     => in_q,
            in_valid      => in_valid,
            in_ready      => ready_q,
            out_sample    => int_q,
            out_valid     => int_valid_q
        );

    -- Ambas ramas reciben el mismo control y el mismo in_valid, asi que
    -- ready_i y ready_q son identicos. Se hace el AND de todas formas: si
    -- alguna vez dejaran de serlo, el AND pierde ancho de banda pero NO
    -- pierde muestras, que es el fallo que si seria silencioso.
    in_ready <= ready_i and ready_q;

    -- synthesis translate_off
    check_lockstep : process(clock)
    begin
        if( rising_edge(clock) and reset = '0' ) then
            assert int_valid_i = int_valid_q
                report "receptorfm_tx_chain: las ramas I y Q del interpolador se han desincronizado"
                severity failure;
        end if;
    end process;
    -- synthesis translate_on

    U_mixer : entity work.nco_mixer
        generic map (
            SAMPLE_WIDTH => SAMPLE_WIDTH
        )
        port map (
            clock     => clock,
            reset     => reset,
            dphase    => dphase,
            in_i      => int_i,
            in_q      => int_q,
            in_valid  => int_valid_i,
            out_i     => out_i,
            out_q     => out_q,
            out_valid => out_valid
        );

end architecture;
